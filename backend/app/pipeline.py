"""Async claim-processing pipeline with worker pool, retries, progress tracking, and audit logging."""

from __future__ import annotations

import queue
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from . import db
from .clause_reasoner import build_clause_narrative
from .config import JOB_MAX_RETRIES, UPLOAD_DIR, WORKER_CONCURRENCY
from .extraction import extract_all_pages_and_consolidate
from .fraud import detect_fraud_signals
from .ingestion import ingest_claim_files
from .rules_engine import adjudicate_claim
from .soap_client import soap_client


class ClaimJobQueue:
    """In-process bounded thread-pool queue with retry/backoff and progress updates."""

    def __init__(self, concurrency: int = WORKER_CONCURRENCY):
        self._q: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._concurrency = max(1, concurrency)
        self._started = False
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            for i in range(self._concurrency):
                t = threading.Thread(target=self._worker, name=f"claim-worker-{i+1}", daemon=True)
                t.start()
            self._started = True

    def enqueue(self, job: Dict[str, Any]) -> None:
        self.start()
        self._q.put(job)

    def _worker(self) -> None:
        while True:
            job = self._q.get()
            try:
                self._run_with_retries(job)
            finally:
                self._q.task_done()

    def _run_with_retries(self, job: Dict[str, Any]) -> None:
        claim_id = job["claim_id"]
        attempt = 0
        while attempt < JOB_MAX_RETRIES:
            attempt += 1
            try:
                process_claim_sync(
                    claim_id=claim_id,
                    policy_number=job.get("policy_number", ""),
                    network=job.get("network"),
                    local_files=job.get("local_files"),
                    file_urls=job.get("file_urls"),
                    source=job.get("source", "workbench"),
                    policy_override=job.get("policy_override"),
                    use_soap_cache=job.get("use_soap_cache", True),
                )
                return
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                if attempt >= JOB_MAX_RETRIES:
                    db.update_claim_progress(claim_id, "failed", 0, "Failed after retries", error=err_msg, retries=attempt)
                    db.log_audit(
                        claim_id=claim_id,
                        actor="pipeline",
                        role="system",
                        event_type="PIPELINE_FAILED",
                        summary=f"Claim processing failed after {attempt} attempts: {err_msg}",
                        after={"traceback": traceback.format_exc()[-1000:]},
                    )
                    return
                db.update_claim_progress(claim_id, "processing", 10, f"Retrying ({attempt}/{JOB_MAX_RETRIES})...", error=err_msg, retries=attempt)
                time.sleep(1.5 * attempt)


job_queue = ClaimJobQueue()


import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

from .config import JOB_MAX_RETRIES, MAX_UPLOAD_BYTES, MAX_UPLOAD_FILES, UPLOAD_DIR, WORKER_CONCURRENCY

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sanitize_claim_id(claim_id: str) -> str:
    cid = (claim_id or "").strip()
    if not SAFE_ID_RE.match(cid):
        raise ValueError("Invalid claim_id: must be 1-64 chars of letters, digits, '_' or '-'.")
    return cid


def _validate_public_http_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Blocked non-HTTP(S) URL: {url}")
    host = parsed.hostname.strip().lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError(f"Blocked local hostname: {host}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"DNS lookup failed for {host}: {exc}") from exc
    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValueError(f"Blocked non-public destination IP ({ip_str}) for host {host}")


def _download_urls(claim_id: str, urls: List[str]) -> List[Path]:
    safe_cid = sanitize_claim_id(claim_id)
    if len(urls) > MAX_UPLOAD_FILES:
        raise ValueError(f"Too many files ({len(urls)} > max {MAX_UPLOAD_FILES})")
    dest_dir = (UPLOAD_DIR / safe_cid).resolve()
    if UPLOAD_DIR.resolve() not in dest_dir.parents:
        raise ValueError("Invalid upload path")
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    with httpx.Client(timeout=45.0, follow_redirects=False) as client:
        for i, raw_url in enumerate(urls):
            current_url = raw_url
            resp = None
            for _hop in range(5):
                _validate_public_http_url(current_url)
                resp = client.get(current_url)
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        raise ValueError("Redirect without Location header")
                    current_url = urljoin(current_url, loc)
                    continue
                break
            if resp is None:
                raise ValueError("Too many redirects while downloading file")
            resp.raise_for_status()
            content = resp.content
            if len(content) > MAX_UPLOAD_BYTES:
                raise ValueError(f"File exceeds max allowed size ({MAX_UPLOAD_BYTES // (1024*1024)} MB)")
            raw_name = Path(current_url.split("?")[0]).name or f"file_{i+1}.pdf"
            safe_name = "".join(c for c in raw_name if c.isalnum() or c in "._-").lstrip(".") or f"file_{i+1}.bin"
            dest = (dest_dir / safe_name).resolve()
            if dest_dir not in dest.parents:
                raise ValueError("Invalid target filename")
            dest.write_bytes(content)
            saved.append(dest)
    return saved


def _fallback_policy(policy_number: str, extracted: Dict[str, Any]) -> Dict[str, Any]:
    """Graceful fallback when SOAP core is unreachable (uses member ID card data)."""
    ext = extracted.get("extended", {})
    fields = extracted.get("fields", {})
    return {
        "PolicyNumber": policy_number or ext.get("policy_number") or "UNKNOWN",
        "Plan": ext.get("plan_from_id") or "Starr Smart Health",
        "MemberName": fields.get("patient_name") or "",
        "Age": ext.get("age"),
        "Gender": "",
        "DateOfBirth": ext.get("dob") or "",
        "SumInsured": ext.get("sum_insured_from_id") or 500000,
        "FirstPolicyStartDate": "2023-01-01",
        "_fallback_from_id": True,
    }


def process_claim_sync(
    *,
    claim_id: str,
    policy_number: str,
    network: Optional[bool] = None,
    local_files: Optional[List[Path]] = None,
    file_urls: Optional[List[str]] = None,
    source: str = "workbench",
    policy_override: Optional[Dict[str, Any]] = None,
    use_soap_cache: bool = True,
    force_rules_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute full ingestion -> OCR -> extraction -> SOAP policy -> fraud -> adjudication."""
    t_total_start = time.perf_counter()
    timings: Dict[str, float] = {}

    # 1. File acquisition
    db.update_claim_progress(claim_id, "processing", 15, "Acquiring claim documents")
    t0 = time.perf_counter()
    files: List[Path] = list(local_files or [])
    if file_urls:
        files.extend(_download_urls(claim_id, file_urls))
    if not files:
        raise ValueError(f"No files provided for claim {claim_id}")
    timings["download_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    # 2. OCR & page classification (M2)
    db.update_claim_progress(claim_id, "processing", 35, f"Running OCR & classifying {len(files)} file(s)")
    t0 = time.perf_counter()
    pages = ingest_claim_files(claim_id, files)
    timings["ocr_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    # 3. Structured extraction (M2)
    db.update_claim_progress(claim_id, "processing", 58, "Extracting structured fields & line items")
    t0 = time.perf_counter()
    extracted = extract_all_pages_and_consolidate(pages)
    timings["extract_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    effective_policy_no = policy_number or extracted.get("extended", {}).get("policy_number") or ""

    # 4. SOAP Core policy lookup (M6)
    db.update_claim_progress(claim_id, "processing", 72, f"Fetching policy {effective_policy_no} from SOAP core")
    t0 = time.perf_counter()
    policy: Dict[str, Any]
    if policy_override:
        policy = dict(policy_override)
    elif effective_policy_no:
        try:
            policy = soap_client.get_policy(effective_policy_no, use_cache=use_soap_cache)
        except Exception as exc:
            policy = _fallback_policy(effective_policy_no, extracted)
            policy["_soap_error"] = str(exc)
    else:
        policy = _fallback_policy("", extracted)
    timings["soap_policy_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    # 5. Fraud & quality checks (M4)
    db.update_claim_progress(claim_id, "processing", 84, "Running fraud & cross-document checks")
    t0 = time.perf_counter()
    other_bills = db.get_other_claim_bill_signatures(exclude_claim_id=claim_id)
    fraud_flags = detect_fraud_signals(
        claim_id=claim_id,
        pages=pages,
        extracted=extracted,
        policy=policy,
        other_claim_bills=other_bills,
    )
    timings["fraud_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    # 6. Deterministic versioned rules adjudication (M3 + M7)
    db.update_claim_progress(claim_id, "processing", 94, "Applying deterministic policy rules")
    t0 = time.perf_counter()
    fields = extracted.get("fields", {})
    ext = extracted.get("extended", {})
    adjudication = adjudicate_claim(
        line_items=extracted.get("line_items", []),
        policy=policy,
        admission_date=fields.get("admission_date"),
        discharge_date=fields.get("discharge_date"),
        diagnosis=fields.get("diagnosis") or "",
        procedure=ext.get("procedure") or "",
        discharge_text=extracted.get("discharge_text") or "",
        room_info=extracted.get("room_info") or {},
        fraud_flags=fraud_flags,
        network=network,
        extracted_age=ext.get("age"),
        force_rules_version=force_rules_version,
    )
    adjudication["narrative"] = build_clause_narrative(adjudication, fraud_flags)
    timings["rules_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    timings["total_ms"] = round((time.perf_counter() - t_total_start) * 1000, 1)

    # Estimate INR cost per claim (local Tesseract compute ~₹0.05/page; zero LLM token cost in local mode)
    cost_inr = round(len(pages) * 0.05, 3)

    db.save_claim_result(
        claim_id=claim_id,
        pages=pages,
        extracted=extracted,
        policy=policy,
        fraud_flags=fraud_flags,
        adjudication=adjudication,
        timings=timings,
        cost_inr=cost_inr,
    )
    db.log_audit(
        claim_id=claim_id,
        actor="copilot-engine",
        role="system",
        event_type="AUTO_ADJUDICATED",
        summary=(
            f"Auto-adjudicated {claim_id} ({adjudication['rules_version']}, {adjudication['claim_type']}): "
            f"{adjudication['decision'].upper()} — INR {adjudication['payable_amount']:,} "
            f"of INR {adjudication['total_billed']:,}"
            + (f" | flags: {', '.join(f['code'] for f in fraud_flags)}" if fraud_flags else "")
        ),
        after={
            "decision": adjudication["decision"],
            "payable_amount": adjudication["payable_amount"],
            "claim_type": adjudication["claim_type"],
            "rules_version": adjudication["rules_version"],
            "fraud_flags": [f["code"] for f in fraud_flags],
            "network": network,
        },
        reason=adjudication["reason"],
    )
    return {
        "claim_id": claim_id,
        "pages": len(pages),
        "extracted": extracted,
        "policy": policy,
        "fraud_flags": fraud_flags,
        "adjudication": adjudication,
        "timings": timings,
        "cost_inr": cost_inr,
    }


def re_adjudicate_existing_claim(claim_id: str, network: Optional[bool], actor: str = "officer") -> Dict[str, Any]:
    """Re-run deterministic rules immediately when an officer updates hospital network status."""
    claim = db.get_claim(claim_id)
    if not claim:
        raise ValueError(f"Claim {claim_id} not found")
    before = {
        "network": claim["network"],
        "decision": claim["decision"],
        "payable_amount": claim["payable_amount"],
    }
    extracted = claim.get("extracted", {})
    fields = extracted.get("fields", {})
    ext = extracted.get("extended", {})
    policy = claim.get("policy", {})
    fraud_flags = claim.get("fraud_flags", [])

    adjudication = adjudicate_claim(
        line_items=extracted.get("line_items", []),
        policy=policy,
        admission_date=fields.get("admission_date"),
        discharge_date=fields.get("discharge_date"),
        diagnosis=fields.get("diagnosis") or "",
        procedure=ext.get("procedure") or "",
        discharge_text=extracted.get("discharge_text") or "",
        room_info=extracted.get("room_info") or {},
        fraud_flags=fraud_flags,
        network=network,
        extracted_age=ext.get("age"),
    )
    adjudication["narrative"] = build_clause_narrative(adjudication, fraud_flags)

    net_val = None if network is None else (1 if network else 0)
    now = db.utc_now_iso()
    import json
    with db.db_session() as conn:
        db._exec(
            conn,
            """
            UPDATE claims SET
                network=?, claim_type=?, rules_version=?, decision=?, auto_decision=?,
                payable_amount=?, auto_payable_amount=?, adjudication_json=?, updated_at=?
            WHERE claim_id=?
            """,
            (
                net_val,
                adjudication["claim_type"],
                adjudication["rules_version"],
                adjudication["decision"],
                adjudication["decision"],
                adjudication["payable_amount"],
                adjudication["payable_amount"],
                json.dumps(adjudication),
                now,
                claim_id,
            ),
        )
    after = {
        "network": network,
        "decision": adjudication["decision"],
        "payable_amount": adjudication["payable_amount"],
        "rules_version": adjudication["rules_version"],
        "copay_effective_rate": adjudication["copay"]["effective_rate"],
    }
    db.log_audit(
        claim_id=claim_id,
        actor=actor,
        role="officer",
        event_type="NETWORK_UPDATED_READJUDICATED",
        summary=f"Hospital network set to {network}; re-adjudicated payable INR {before['payable_amount']:,} → INR {after['payable_amount']:,}",
        before=before,
        after=after,
        reason="Officer updated hospital network status in workbench",
    )
    return db.get_claim(claim_id)  # type: ignore[return-value]
