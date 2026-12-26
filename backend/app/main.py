"""FastAPI server for Starr Health Claims Copilot.

Serves both the REST API (including the exact evaluator test hook at /api/eval/claims)
and the built React/Vite officer workbench SPA on a single port.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .clause_reasoner import answer_claim_question
from .config import (
    ALLOWED_UPLOAD_EXTENSIONS,
    CORS_ORIGINS,
    DATA_RESIDENCY_REGION,
    ENABLE_EVAL_HOOK,
    ENABLE_V2027_RULES,
    EVAL_HOOK_TOKEN,
    FRONTEND_DIST_DIR,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_FILES,
    PERSISTENCE_MODE,
    RENDER_DIR,
    RULES_V2027_EFFECTIVE_DATE,
    SEED_CLAIMS_DIR,
    SEED_INDEX_PATH,
    UPLOAD_DIR,
    WORKBENCH_API_KEY,
)
from .pipeline import (
    _validate_public_http_url,
    job_queue,
    process_claim_sync,
    re_adjudicate_existing_claim,
    sanitize_claim_id,
)
from .soap_client import soap_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    # On ephemeral hosts (e.g. Render Free), seed the latest committed eval report if DB is fresh
    try:
        if not db.list_eval_runs(limit=1):
            report_path = Path(__file__).resolve().parent.parent.parent / "evals" / "latest_report.json"
            if report_path.exists():
                rep = json.loads(report_path.read_text(encoding="utf-8"))
                db.save_eval_run(
                    "gold_20 + m7_6 (v1.1.0 final)",
                    "v2027.1",
                    rep.get("metrics", {}),
                    rep.get("gold_details", []),
                )
    except Exception:
        pass
    job_queue.start()
    # Automatically resume any dataset-seeded claims interrupted by a container restart/sleep
    try:
        if SEED_INDEX_PATH.exists() and SEED_CLAIMS_DIR.exists():
            incomplete = db.list_incomplete_seed_claims()
            if incomplete:
                idx_map = {c["claim_id"]: c for c in json.loads(SEED_INDEX_PATH.read_text(encoding="utf-8"))}
                for row in incomplete:
                    cid = row["claim_id"]
                    meta = idx_map.get(cid)
                    if not meta:
                        continue
                    cdir = SEED_CLAIMS_DIR / cid
                    files = [cdir / fn for fn in meta["files"] if (cdir / fn).exists()]
                    if files:
                        net_val = None if row.get("network") is None else bool(row["network"])
                        job_queue.enqueue(
                            {
                                "claim_id": cid,
                                "policy_number": row.get("policy_number") or meta["policy_number"],
                                "network": net_val,
                                "local_files": files,
                                "source": "seed",
                                "use_soap_cache": True,
                            }
                        )
    except Exception:
        pass
    yield


app = FastAPI(
    title="Starr Health Claims Copilot",
    version="1.2.1",
    description="AI-assisted health insurance claims adjudication, fraud detection, SOAP core adapter, and officer workbench.",
    lifespan=lifespan,
)

# Restrict CORS to explicit allowlist when configured; never pair allow_origins=["*"] with credentials
if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    )


def _extract_presented_token(request: Request) -> str:
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        return api_key
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


@app.middleware("http")
async def security_and_auth_middleware(request: Request, call_next):
    path = request.url.path

    # Optional fail-closed API key authentication for real-PHI deployments
    if request.method != "OPTIONS":
        if path.startswith("/api/eval/claims") and EVAL_HOOK_TOKEN:
            tok = _extract_presented_token(request)
            if not tok or not secrets.compare_digest(tok, EVAL_HOOK_TOKEN):
                return JSONResponse({"detail": "Unauthorized eval hook request"}, status_code=401)
        elif (
            WORKBENCH_API_KEY
            and path.startswith("/api/")
            and path != "/api/health"
            and not path.startswith("/api/eval/claims")
        ):
            tok = _extract_presented_token(request)
            if not tok or not secrets.compare_digest(tok, WORKBENCH_API_KEY):
                return JSONResponse({"detail": "Unauthorized: valid API key required"}, status_code=401)

    response = await call_next(request)
    # Security hardening headers
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if path.startswith("/api/") and "/image" not in path:
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


# ---------------- Request Models ----------------


class EvalClaimRequest(BaseModel):
    claim_id: str
    policy_number: str
    files: List[str] = Field(default_factory=list)
    network: Optional[bool] = None


class NetworkUpdateRequest(BaseModel):
    network: Optional[bool] = None
    actor: str = "officer@starrhealth.in"


class OverrideDecisionRequest(BaseModel):
    decision: str  # approve | partial | reject | query
    payable_amount: int
    reason: str
    actor: str = "officer@starrhealth.in"


class SoapPushRequest(BaseModel):
    actor: str = "officer@starrhealth.in"
    remarks: Optional[str] = None
    force_new_request_id: bool = False


class ChatRequest(BaseModel):
    question: str


class SeedRequest(BaseModel):
    claim_ids: Optional[List[str]] = None
    limit: int = 10
    skip_existing: bool = True


# ---------------- Health & Metadata ----------------


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "starr-health-claims-copilot",
        "version": "1.2.1",
        "persistence": PERSISTENCE_MODE,
        "auth_enabled": bool(WORKBENCH_API_KEY),
        "eval_hook_auth_enabled": bool(EVAL_HOOK_TOKEN),
        "rules_v2027_enabled": ENABLE_V2027_RULES,
        "rules_v2027_effective_date": RULES_V2027_EFFECTIVE_DATE,
        "eval_hook_enabled": ENABLE_EVAL_HOOK,
        "data_residency": DATA_RESIDENCY_REGION,
        "soap": soap_client.health_summary(),
    }


@app.get("/api/dashboard")
def dashboard() -> Dict[str, Any]:
    metrics = db.get_dashboard_metrics()
    eval_runs = db.list_eval_runs(limit=1)
    return {
        "metrics": metrics,
        "latest_eval": eval_runs[0] if eval_runs else None,
        "seed_status": db.get_seed_status(batch_size=10),
        "persistence": PERSISTENCE_MODE,
        "soap": soap_client.health_summary(),
        "rules": {
            "active_versions": ["v2026.1 (< 2027-01-01)", "v2027.1 (>= 2027-01-01)"],
            "v2027_enabled": ENABLE_V2027_RULES,
            "cutoff_date": RULES_V2027_EFFECTIVE_DATE,
        },
        "data_residency": DATA_RESIDENCY_REGION,
    }


# ---------------- Exact Automated Test Hook (M7 updated) ----------------


@app.post("/api/eval/claims")
def eval_hook_submit(req: EvalClaimRequest) -> Dict[str, Any]:
    """Automated evaluator hook. Keep request/response schema exact."""
    if not ENABLE_EVAL_HOOK:
        raise HTTPException(status_code=403, detail="Eval hook is disabled (set ENABLE_EVAL_HOOK=true).")
    try:
        cid = sanitize_claim_id(req.claim_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not req.files:
        raise HTTPException(status_code=400, detail="files list must not be empty")
    if len(req.files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"Too many files (max {MAX_UPLOAD_FILES})")
    for url in req.files:
        try:
            _validate_public_http_url(url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Rejected file URL: {exc}")

    db.upsert_claim_shell(
        claim_id=cid,
        policy_number=req.policy_number,
        network=req.network,
        source="eval_hook",
    )
    db.log_audit(
        claim_id=cid,
        actor="eval-hook",
        role="evaluator",
        event_type="CLAIM_QUEUED",
        summary=f"Queued claim {cid} via /api/eval/claims ({len(req.files)} files, network={req.network})",
        after={"policy_number": req.policy_number, "network": req.network, "file_count": len(req.files)},
    )
    job_queue.enqueue(
        {
            "claim_id": cid,
            "policy_number": req.policy_number,
            "network": req.network,
            "file_urls": req.files,
            "source": "eval_hook",
            "use_soap_cache": True,
        }
    )
    return {"status_url": f"/api/eval/claims/{cid}"}


@app.get("/api/eval/claims/{claim_id}")
def eval_hook_status(claim_id: str) -> Dict[str, Any]:
    """Automated evaluator polling endpoint with M7 claim_type field."""
    if not ENABLE_EVAL_HOOK:
        raise HTTPException(status_code=403, detail="Eval hook is disabled.")
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found")

    status = claim["status"]
    if status != "ready":
        out: Dict[str, Any] = {"status": status}
        if status == "failed" and claim.get("error"):
            out["error"] = claim["error"]
        return out

    ext_fields = (claim.get("extracted") or {}).get("fields") or {}
    fraud_codes = [f["code"] for f in (claim.get("fraud_flags") or []) if f.get("code")]
    return {
        "status": "ready",
        "result": {
            "decision": claim["decision"],
            "payable_amount": int(claim["payable_amount"] or 0),
            "claim_type": claim.get("claim_type") or "inpatient",
            "fields": {
                "patient_name": ext_fields.get("patient_name") or claim.get("patient_name") or "",
                "admission_date": ext_fields.get("admission_date") or claim.get("admission_date") or "",
                "discharge_date": ext_fields.get("discharge_date") or claim.get("discharge_date") or "",
                "diagnosis": ext_fields.get("diagnosis") or claim.get("diagnosis") or "",
                "total_billed": int(ext_fields.get("total_billed") or claim.get("total_billed") or 0),
            },
            "fraud_flags": fraud_codes,
        },
    }


# ---------------- Workbench Claims API (M2, M4, M5, M6, M7) ----------------


@app.get("/api/claims")
def list_claims_api(
    status: Optional[str] = Query(None),
    decision: Optional[str] = Query(None),
    claim_type: Optional[str] = Query(None),
    has_fraud: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
) -> Dict[str, Any]:
    items = db.list_claims(status=status, decision=decision, claim_type=claim_type, has_fraud=has_fraud, search=search)
    return {"claims": items, "count": len(items)}


@app.get("/api/claims/{claim_id}")
def get_claim_api(claim_id: str) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found")
    return claim


@app.get("/api/claims/{claim_id}/pages/{page_id}/image")
def get_page_image(claim_id: str, page_id: str):
    try:
        safe_cid = sanitize_claim_id(claim_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    claim = db.get_claim(safe_cid)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    page = next((p for p in claim.get("pages", []) if p["page_id"] == page_id), None)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")

    # Never mark claim documents as public so shared proxies/CDNs do not cache them
    cache_headers = {"Cache-Control": "private, max-age=300"}
    img_path = Path(page["image_path"])

    # Fast path: serve existing cached JPEG/PNG directly if present
    safe_stem = Path(page["filename"]).stem
    jpg_cache = (RENDER_DIR / safe_cid / f"{safe_stem}_p{int(page.get('page_number') or 1)}.jpg").resolve()
    if RENDER_DIR.resolve() not in jpg_cache.parents:
        raise HTTPException(status_code=400, detail="Invalid page path")
    if jpg_cache.exists():
        return FileResponse(str(jpg_cache), media_type="image/jpeg", headers=cache_headers)
    if img_path.exists():
        return FileResponse(str(img_path), media_type="image/png", headers=cache_headers)

    # Ephemeral-host recovery: lightweight render (NO OpenCV, NO PNG optimize=True!)
    candidate_src = Path(page.get("source_path") or "")
    if not candidate_src.exists():
        candidate_src = (SEED_CLAIMS_DIR / safe_cid / Path(page["filename"]).name).resolve()
        if SEED_CLAIMS_DIR.resolve() not in candidate_src.parents:
            raise HTTPException(status_code=400, detail="Invalid source path")
    if not candidate_src.exists():
        raise HTTPException(status_code=404, detail="Rendered page image missing")

    ext = candidate_src.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return FileResponse(str(candidate_src), media_type="image/jpeg", headers=cache_headers)
    if ext == ".png":
        return FileResponse(str(candidate_src), media_type="image/png", headers=cache_headers)
    if ext == ".webp":
        return FileResponse(str(candidate_src), media_type="image/webp", headers=cache_headers)

    try:
        import pymupdf

        out_dir = (RENDER_DIR / safe_cid).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open(str(candidate_src))
        pidx = max(0, min(len(doc) - 1, int(page.get("page_number") or 1) - 1))
        pix = doc[pidx].get_pixmap(dpi=130, alpha=False)
        pix.save(str(jpg_cache), jpg_quality=82)
        doc.close()
        return FileResponse(str(jpg_cache), media_type="image/jpeg", headers=cache_headers)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not render PDF page image")


@app.post("/api/claims/upload")
async def upload_claim(
    policy_number: str = Form(""),
    claim_id: str = Form(""),
    network: str = Form("unknown"),
    files: List[UploadFile] = File(...),
) -> Dict[str, Any]:
    raw_cid = claim_id.strip() or f"CLM-{uuid.uuid4().hex[:6].upper()}"
    try:
        cid = sanitize_claim_id(raw_cid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"Too many files (max {MAX_UPLOAD_FILES})")

    net_val: Optional[bool]
    if network.lower() == "true":
        net_val = True
    elif network.lower() == "false":
        net_val = False
    else:
        net_val = None

    dest_dir = (UPLOAD_DIR / cid).resolve()
    if UPLOAD_DIR.resolve() not in dest_dir.parents:
        raise HTTPException(status_code=400, detail="Invalid upload directory")
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved_paths: List[Path] = []
    for f in files:
        base_name = Path(f.filename or "doc.pdf").name
        ext = Path(base_name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
            )
        safe_name = "".join(c for c in base_name if c.isalnum() or c in "._-").lstrip(".") or f"doc{ext}"
        dest = (dest_dir / safe_name).resolve()
        if dest_dir not in dest.parents:
            raise HTTPException(status_code=400, detail="Invalid filename")
        content = await f.read()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"File '{safe_name}' exceeds max size ({MAX_UPLOAD_BYTES // (1024*1024)} MB)",
            )
        dest.write_bytes(content)
        saved_paths.append(dest)

    db.upsert_claim_shell(claim_id=cid, policy_number=policy_number.strip(), network=net_val, source="workbench")
    db.log_audit(
        claim_id=cid,
        actor="officer@starrhealth.in",
        role="officer",
        event_type="CLAIM_UPLOADED",
        summary=f"Uploaded {len(saved_paths)} file(s) for {cid} (policy={policy_number or 'auto'}, network={net_val})",
    )
    job_queue.enqueue(
        {
            "claim_id": cid,
            "policy_number": policy_number.strip(),
            "network": net_val,
            "local_files": saved_paths,
            "source": "workbench",
            "use_soap_cache": True,
        }
    )
    return {"claim_id": cid, "status": "queued", "status_url": f"/api/claims/{cid}"}


@app.patch("/api/claims/{claim_id}/network")
def update_claim_network(claim_id: str, req: NetworkUpdateRequest) -> Dict[str, Any]:
    try:
        return re_adjudicate_existing_claim(claim_id, req.network, actor=req.actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/claims/{claim_id}/override")
def override_claim_decision(claim_id: str, req: OverrideDecisionRequest) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    dec = req.decision.strip().lower()
    if dec not in ("approve", "partial", "reject", "query"):
        raise HTTPException(status_code=400, detail="decision must be approve, partial, reject, or query")
    if not req.reason.strip():
        raise HTTPException(status_code=400, detail="Override reason is required for audit compliance")

    before = {"decision": claim["decision"], "payable_amount": claim["payable_amount"]}
    after = {"decision": dec, "payable_amount": max(0, int(req.payable_amount))}
    now = db.utc_now_iso()
    with db.db_session() as conn:
        db._exec(
            conn,
            """
            UPDATE claims SET decision=?, payable_amount=?, overridden=1,
            override_reason=?, override_actor=?, updated_at=?
            WHERE claim_id=?
            """,
            (dec, after["payable_amount"], req.reason.strip(), req.actor, now, claim_id),
        )
    db.log_audit(
        claim_id=claim_id,
        actor=req.actor,
        role="officer",
        event_type="OFFICER_OVERRIDE",
        summary=f"Officer set {dec.upper()} INR {after['payable_amount']:,} (was {str(before['decision']).upper()} INR {before['payable_amount'] or 0:,})",
        before=before,
        after=after,
        reason=req.reason.strip(),
    )
    return db.get_claim(claim_id)  # type: ignore[return-value]


@app.post("/api/claims/{claim_id}/soap/push")
def push_claim_to_soap(claim_id: str, req: SoapPushRequest) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    if claim["status"] != "ready":
        raise HTTPException(status_code=400, detail="Claim must be ready before pushing to SOAP core")

    decision = str(claim["decision"] or "query").upper()
    payable = int(claim["payable_amount"] or 0)
    remarks = (req.remarks or claim.get("override_reason") or (claim.get("adjudication") or {}).get("reason") or "Adjudicated by Starr Copilot")[:480]

    # Deterministic idempotency key so retries never create duplicate core submissions
    sig = hashlib.sha256(f"{claim_id}|{decision}|{payable}|{remarks}".encode("utf-8")).hexdigest()[:12]
    request_id = f"{claim_id}-{uuid.uuid4().hex[:8]}" if req.force_new_request_id else f"{claim_id}-{sig}"

    try:
        res = soap_client.submit_claim_decision(
            claim_id=claim_id,
            decision=decision,
            payable_amount=payable,
            remarks=remarks,
            request_id=request_id,
        )
        db.save_soap_submission(
            claim_id=claim_id,
            request_id=request_id,
            action="SubmitClaimDecision",
            decision=decision,
            payable_amount=payable,
            remarks=remarks,
            status=res["status"],
            reference_number=res["reference_number"],
            latency_ms=res["latency_ms"],
            response=res["raw"],
        )
        db.log_audit(
            claim_id=claim_id,
            actor=req.actor,
            role="officer",
            event_type="SOAP_DECISION_PUSHED",
            summary=f"Pushed {decision} INR {payable:,} to SOAP core → {res['status']} (ref {res['reference_number'] or 'N/A'}, reqId {request_id})",
            after=res,
        )
        return {"ok": True, "soap": res, "claim": db.get_claim(claim_id)}
    except Exception as exc:
        db.save_soap_submission(
            claim_id=claim_id,
            request_id=request_id,
            action="SubmitClaimDecision",
            decision=decision,
            payable_amount=payable,
            remarks=remarks,
            status="ERROR",
            reference_number=None,
            latency_ms=None,
            response={},
            error=str(exc),
        )
        db.log_audit(
            claim_id=claim_id,
            actor=req.actor,
            role="officer",
            event_type="SOAP_PUSH_FAILED",
            summary=f"SOAP push failed for {claim_id}: {exc}",
        )
        raise HTTPException(status_code=502, detail=f"SOAP core error: {exc}")


@app.post("/api/claims/{claim_id}/soap/reconcile")
def reconcile_claim_soap_status(claim_id: str) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    try:
        res = soap_client.get_claim_status(claim_id)
        db.save_soap_submission(
            claim_id=claim_id,
            request_id=f"reconcile-{claim_id}",
            action="GetClaimStatus",
            decision=claim.get("decision"),
            payable_amount=int(res["payable_amount"]) if str(res.get("payable_amount", "")).isdigit() else claim.get("payable_amount"),
            remarks="Reconciliation poll",
            status=res["status"],
            reference_number=res["reference_number"],
            latency_ms=res["latency_ms"],
            response=res["raw"],
        )
        db.log_audit(
            claim_id=claim_id,
            actor="officer@starrhealth.in",
            role="officer",
            event_type="SOAP_RECONCILED",
            summary=f"Reconciled SOAP status for {claim_id}: {res['status']} (ref {res['reference_number'] or 'N/A'})",
            after=res,
        )
        return {"ok": True, "soap": res, "claim": db.get_claim(claim_id)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"SOAP reconciliation error: {exc}")


@app.post("/api/claims/{claim_id}/chat")
def claim_chat(claim_id: str, req: ChatRequest) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    return answer_claim_question(claim, req.question)


@app.get("/api/claims/seed/status")
def get_seed_status_api(batch_size: int = Query(10, ge=1, le=60)) -> Dict[str, Any]:
    """Report which dataset claims (CLM001-CLM060) are loaded vs remaining and last batch number."""
    return {
        "persistence": PERSISTENCE_MODE,
        **db.get_seed_status(batch_size=batch_size),
    }


@app.post("/api/claims/seed")
def seed_sample_claims(req: SeedRequest) -> Dict[str, Any]:
    """Automatically load the next batch of unloaded claims from data/claims/ without overwriting existing claims."""
    if not SEED_INDEX_PATH.exists() or not SEED_CLAIMS_DIR.exists():
        raise HTTPException(status_code=404, detail="Claims dataset not mounted on this server.")
    idx = json.loads(SEED_INDEX_PATH.read_text(encoding="utf-8"))
    existing = db.get_existing_claim_ids() if req.skip_existing else set()

    if req.claim_ids:
        target_set = set(req.claim_ids)
        candidates = [c for c in idx if c["claim_id"] in target_set]
        skipped = [c["claim_id"] for c in candidates if c["claim_id"] in existing]
        selected = [c for c in candidates if c["claim_id"] not in existing]
    else:
        limit = max(1, min(60, req.limit))
        unloaded = [c for c in idx if c["claim_id"] not in existing]
        skipped = [c["claim_id"] for c in idx if c["claim_id"] in existing]
        selected = unloaded[:limit]

    queued: List[str] = []
    for c in selected:
        cid = c["claim_id"]
        cdir = SEED_CLAIMS_DIR / cid
        files = [cdir / fn for fn in c["files"] if (cdir / fn).exists()]
        if not files:
            continue
        db.upsert_claim_shell(claim_id=cid, policy_number=c["policy_number"], network=True, source="seed")
        job_queue.enqueue(
            {
                "claim_id": cid,
                "policy_number": c["policy_number"],
                "network": True,
                "local_files": files,
                "source": "seed",
                "use_soap_cache": True,
            }
        )
        queued.append(cid)

    batch_number = None
    if queued:
        batch_number = db.record_seed_batch(queued)
        db.log_audit(
            claim_id=None,
            actor="officer@starrhealth.in",
            role="officer",
            event_type="BATCH_QUEUED",
            summary=f"Batch #{batch_number} queued {len(queued)} new claim(s): {queued[0]}–{queued[-1]} (skipped {len(skipped)} already loaded)",
            after={"batch_number": batch_number, "queued": queued},
        )

    status_after = db.get_seed_status(batch_size=max(1, min(60, req.limit)))
    if not queued:
        message = f"All {status_after['total_dataset_claims']} dataset claims are already loaded."
    else:
        message = (
            f"Batch #{batch_number} queued: {queued[0]}–{queued[-1]} "
            f"({len(queued)} new, {status_after['remaining_count']} remaining)."
        )
    return {
        "batch_number": batch_number,
        "queued": queued,
        "count": len(queued),
        "skipped_existing_count": len(skipped),
        "message": message,
        **status_after,
    }


# ---------------- Audit Log & Evals ----------------


@app.get("/api/audit")
def get_audit_log(claim_id: Optional[str] = Query(None), limit: int = Query(200)) -> Dict[str, Any]:
    return {"events": db.list_audit_log(claim_id=claim_id, limit=min(500, limit))}


@app.get("/api/evals")
def get_eval_runs() -> Dict[str, Any]:
    return {"runs": db.list_eval_runs(limit=10)}


# ---------------- Static SPA Fallback ----------------

if FRONTEND_DIST_DIR.exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = FRONTEND_DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        index_html = FRONTEND_DIST_DIR / "index.html"
        if index_html.exists():
            return FileResponse(str(index_html))
        return JSONResponse({"message": "Starr Health Claims Copilot API is running. Build frontend/dist to view the UI."})
