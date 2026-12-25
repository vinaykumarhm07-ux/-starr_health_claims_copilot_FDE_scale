"""SQLite (WAL) persistence layer for claims, pages, line items, SOAP sync, audit trail, and eval runs."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from .config import DB_PATH

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        _local.conn = conn
    return conn


@contextmanager
def db_session():
    conn = _get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db() -> None:
    global _initialized
    with _init_lock:
        if _initialized:
            return
        with db_session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS claims (
                    claim_id TEXT PRIMARY KEY,
                    policy_number TEXT NOT NULL DEFAULT '',
                    network INTEGER,
                    source TEXT NOT NULL DEFAULT 'workbench',
                    status TEXT NOT NULL DEFAULT 'queued',
                    progress INTEGER NOT NULL DEFAULT 0,
                    current_step TEXT NOT NULL DEFAULT 'Queued',
                    error TEXT,
                    retries INTEGER NOT NULL DEFAULT 0,
                    claim_type TEXT,
                    rules_version TEXT,
                    decision TEXT,
                    auto_decision TEXT,
                    payable_amount INTEGER,
                    auto_payable_amount INTEGER,
                    total_billed INTEGER,
                    patient_name TEXT,
                    admission_date TEXT,
                    discharge_date TEXT,
                    diagnosis TEXT,
                    fraud_flags_json TEXT NOT NULL DEFAULT '[]',
                    extracted_json TEXT NOT NULL DEFAULT '{}',
                    adjudication_json TEXT NOT NULL DEFAULT '{}',
                    policy_json TEXT NOT NULL DEFAULT '{}',
                    timings_json TEXT NOT NULL DEFAULT '{}',
                    cost_inr REAL NOT NULL DEFAULT 0.0,
                    overridden INTEGER NOT NULL DEFAULT 0,
                    override_reason TEXT,
                    override_actor TEXT,
                    soap_status TEXT,
                    soap_ref TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    ready_at TEXT
                );

                CREATE TABLE IF NOT EXISTS claim_pages (
                    page_id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    page_type TEXT NOT NULL,
                    page_type_confidence REAL NOT NULL DEFAULT 0.0,
                    language TEXT NOT NULL DEFAULT 'eng',
                    ocr_confidence REAL NOT NULL DEFAULT 0.0,
                    ocr_text TEXT NOT NULL DEFAULT '',
                    sha256_hash TEXT NOT NULL DEFAULT '',
                    phash TEXT NOT NULL DEFAULT '',
                    bill_no TEXT,
                    gstin TEXT,
                    printed_total REAL,
                    extracted_fields_json TEXT NOT NULL DEFAULT '{}',
                    image_path TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    is_intra_claim_dup INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_pages_claim ON claim_pages(claim_id);
                CREATE INDEX IF NOT EXISTS idx_pages_billno ON claim_pages(bill_no);
                CREATE INDEX IF NOT EXISTS idx_pages_sha ON claim_pages(sha256_hash);

                CREATE TABLE IF NOT EXISTS claim_lines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT NOT NULL,
                    line_order INTEGER NOT NULL,
                    description TEXT NOT NULL,
                    category TEXT NOT NULL,
                    billed_amount REAL NOT NULL,
                    non_payable_deduction REAL NOT NULL DEFAULT 0.0,
                    proportionate_deduction REAL NOT NULL DEFAULT 0.0,
                    ratio REAL NOT NULL DEFAULT 1.0,
                    payable_amount REAL NOT NULL DEFAULT 0.0,
                    clause TEXT,
                    reason TEXT,
                    source_page_id TEXT,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS soap_submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    decision TEXT,
                    payable_amount INTEGER,
                    remarks TEXT,
                    status TEXT NOT NULL,
                    reference_number TEXT,
                    latency_ms REAL,
                    response_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT,
                    actor TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'system',
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    before_json TEXT,
                    after_json TEXT,
                    reason TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_audit_claim ON audit_log(claim_id);
                CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(created_at DESC);

                CREATE TABLE IF NOT EXISTS eval_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_name TEXT NOT NULL,
                    rules_version TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
        _initialized = True


def log_audit(
    *,
    claim_id: Optional[str],
    actor: str,
    role: str,
    event_type: str,
    summary: str,
    before: Any = None,
    after: Any = None,
    reason: Optional[str] = None,
) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO audit_log (claim_id, actor, role, event_type, summary, before_json, after_json, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                claim_id,
                actor,
                role,
                event_type,
                summary,
                json.dumps(before) if before is not None else None,
                json.dumps(after) if after is not None else None,
                reason,
                utc_now_iso(),
            ),
        )


def _row_to_claim_dict(row: sqlite3.Row, include_heavy: bool = True) -> Dict[str, Any]:
    d = dict(row)
    d["network"] = None if d["network"] is None else bool(d["network"])
    d["overridden"] = bool(d["overridden"])
    d["fraud_flags"] = json.loads(d.pop("fraud_flags_json") or "[]")
    if include_heavy:
        d["extracted"] = json.loads(d.pop("extracted_json") or "{}")
        d["adjudication"] = json.loads(d.pop("adjudication_json") or "{}")
        d["policy"] = json.loads(d.pop("policy_json") or "{}")
        d["timings"] = json.loads(d.pop("timings_json") or "{}")
    else:
        d.pop("extracted_json", None)
        d.pop("adjudication_json", None)
        d.pop("policy_json", None)
        d["timings"] = json.loads(d.pop("timings_json") or "{}")
    return d


def upsert_claim_shell(
    *,
    claim_id: str,
    policy_number: str,
    network: Optional[bool],
    source: str,
) -> None:
    now = utc_now_iso()
    net_val = None if network is None else (1 if network else 0)
    with db_session() as conn:
        existing = conn.execute("SELECT claim_id FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE claims SET policy_number=?, network=?, source=?, status='queued',
                progress=0, current_step='Queued', error=NULL, updated_at=?
                WHERE claim_id=?
                """,
                (policy_number, net_val, source, now, claim_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO claims (claim_id, policy_number, network, source, status, progress, current_step, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', 0, 'Queued', ?, ?)
                """,
                (claim_id, policy_number, net_val, source, now, now),
            )


def update_claim_progress(claim_id: str, status: str, progress: int, step: str, error: Optional[str] = None, retries: Optional[int] = None) -> None:
    now = utc_now_iso()
    with db_session() as conn:
        if retries is not None:
            conn.execute(
                "UPDATE claims SET status=?, progress=?, current_step=?, error=?, retries=?, updated_at=? WHERE claim_id=?",
                (status, progress, step, error, retries, now, claim_id),
            )
        else:
            conn.execute(
                "UPDATE claims SET status=?, progress=?, current_step=?, error=?, updated_at=? WHERE claim_id=?",
                (status, progress, step, error, now, claim_id),
            )


def save_claim_result(
    *,
    claim_id: str,
    pages: List[Dict[str, Any]],
    extracted: Dict[str, Any],
    policy: Dict[str, Any],
    fraud_flags: List[Dict[str, Any]],
    adjudication: Dict[str, Any],
    timings: Dict[str, Any],
    cost_inr: float,
) -> None:
    now = utc_now_iso()
    fields = extracted.get("fields", {})
    with db_session() as conn:
        conn.execute("DELETE FROM claim_pages WHERE claim_id=?", (claim_id,))
        conn.execute("DELETE FROM claim_lines WHERE claim_id=?", (claim_id,))

        for p in pages:
            conn.execute(
                """
                INSERT INTO claim_pages (
                    page_id, claim_id, filename, page_number, page_type, page_type_confidence,
                    language, ocr_confidence, ocr_text, sha256_hash, phash, bill_no, gstin,
                    printed_total, extracted_fields_json, image_path, source_path,
                    is_intra_claim_dup, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p["page_id"],
                    claim_id,
                    p["filename"],
                    p["page_number"],
                    p["page_type"],
                    p.get("page_type_confidence", 0.0),
                    p.get("language", "eng"),
                    p.get("ocr_confidence", 0.0),
                    p.get("ocr_text", ""),
                    p.get("sha256_hash", ""),
                    p.get("phash", ""),
                    p.get("bill_no"),
                    p.get("gstin"),
                    p.get("printed_total"),
                    json.dumps(p.get("extracted_fields", {})),
                    p["image_path"],
                    p["source_path"],
                    1 if p.get("is_intra_claim_dup") else 0,
                    now,
                ),
            )

        bill_page_id = extracted.get("primary_bill_page_id")
        for idx, lr in enumerate(adjudication.get("line_results", [])):
            conn.execute(
                """
                INSERT INTO claim_lines (
                    claim_id, line_order, description, category, billed_amount,
                    non_payable_deduction, proportionate_deduction, ratio,
                    payable_amount, clause, reason, source_page_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim_id,
                    idx,
                    lr["description"],
                    lr["category"],
                    lr["billed_amount"],
                    lr["non_payable_deduction"],
                    lr["proportionate_deduction"],
                    lr["ratio"],
                    lr["payable_amount"],
                    lr.get("clause"),
                    lr.get("reason"),
                    bill_page_id,
                ),
            )

        conn.execute(
            """
            UPDATE claims SET
                status='ready', progress=100, current_step='Ready for review', error=NULL,
                claim_type=?, rules_version=?, decision=?, auto_decision=?,
                payable_amount=?, auto_payable_amount=?, total_billed=?,
                patient_name=?, admission_date=?, discharge_date=?, diagnosis=?,
                fraud_flags_json=?, extracted_json=?, adjudication_json=?,
                policy_json=?, timings_json=?, cost_inr=?, updated_at=?, ready_at=?
            WHERE claim_id=?
            """,
            (
                adjudication["claim_type"],
                adjudication["rules_version"],
                adjudication["decision"],
                adjudication["decision"],
                adjudication["payable_amount"],
                adjudication["payable_amount"],
                adjudication["total_billed"],
                fields.get("patient_name"),
                fields.get("admission_date"),
                fields.get("discharge_date"),
                fields.get("diagnosis"),
                json.dumps(fraud_flags),
                json.dumps(extracted),
                json.dumps(adjudication),
                json.dumps(policy),
                json.dumps(timings),
                round(cost_inr, 4),
                now,
                now,
                claim_id,
            ),
        )


def get_claim(claim_id: str) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM claims WHERE claim_id=?", (claim_id,)).fetchone()
        if not row:
            return None
        claim = _row_to_claim_dict(row, include_heavy=True)
        pages = [
            {
                **dict(pr),
                "extracted_fields": json.loads(pr["extracted_fields_json"] or "{}"),
                "is_intra_claim_dup": bool(pr["is_intra_claim_dup"]),
            }
            for pr in conn.execute("SELECT * FROM claim_pages WHERE claim_id=? ORDER BY filename, page_number", (claim_id,)).fetchall()
        ]
        for p in pages:
            p.pop("extracted_fields_json", None)
        lines = [dict(lr) for lr in conn.execute("SELECT * FROM claim_lines WHERE claim_id=? ORDER BY line_order", (claim_id,)).fetchall()]
        soap_hist = [
            {**dict(sr), "response": json.loads(sr["response_json"] or "{}")}
            for sr in conn.execute("SELECT * FROM soap_submissions WHERE claim_id=? ORDER BY id DESC", (claim_id,)).fetchall()
        ]
        for s in soap_hist:
            s.pop("response_json", None)
        audits = [
            {
                **dict(ar),
                "before": json.loads(ar["before_json"]) if ar["before_json"] else None,
                "after": json.loads(ar["after_json"]) if ar["after_json"] else None,
            }
            for ar in conn.execute("SELECT * FROM audit_log WHERE claim_id=? ORDER BY id DESC LIMIT 100", (claim_id,)).fetchall()
        ]
        for a in audits:
            a.pop("before_json", None)
            a.pop("after_json", None)
        claim["pages"] = pages
        claim["lines"] = lines
        claim["soap_history"] = soap_hist
        claim["audit_log"] = audits
        return claim


def list_claims(
    *,
    status: Optional[str] = None,
    decision: Optional[str] = None,
    claim_type: Optional[str] = None,
    has_fraud: Optional[bool] = None,
    search: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if decision:
        clauses.append("decision = ?")
        params.append(decision)
    if claim_type:
        clauses.append("claim_type = ?")
        params.append(claim_type)
    if has_fraud is True:
        clauses.append("fraud_flags_json != '[]'")
    elif has_fraud is False:
        clauses.append("fraud_flags_json = '[]'")
    if search:
        clauses.append("(claim_id LIKE ? OR patient_name LIKE ? OR policy_number LIKE ? OR diagnosis LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with db_session() as conn:
        rows = conn.execute(f"SELECT * FROM claims {where} ORDER BY created_at DESC LIMIT ?", params).fetchall()
        return [_row_to_claim_dict(r, include_heavy=False) for r in rows]


def get_other_claim_bill_signatures(exclude_claim_id: str) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT p.claim_id, p.page_id, p.filename, p.bill_no, p.gstin, p.printed_total,
                   p.sha256_hash, p.phash, p.ocr_text, c.patient_name
            FROM claim_pages p
            JOIN claims c ON c.claim_id = p.claim_id
            WHERE p.claim_id != ? AND p.page_type = 'bill'
            """,
            (exclude_claim_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def save_soap_submission(
    *,
    claim_id: str,
    request_id: str,
    action: str,
    decision: Optional[str],
    payable_amount: Optional[int],
    remarks: Optional[str],
    status: str,
    reference_number: Optional[str],
    latency_ms: Optional[float],
    response: Dict[str, Any],
    error: Optional[str] = None,
) -> None:
    now = utc_now_iso()
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO soap_submissions (
                claim_id, request_id, action, decision, payable_amount, remarks,
                status, reference_number, latency_ms, response_json, error, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                claim_id,
                request_id,
                action,
                decision,
                payable_amount,
                remarks,
                status,
                reference_number,
                latency_ms,
                json.dumps(response),
                error,
                now,
            ),
        )
        if action in ("SubmitClaimDecision", "GetClaimStatus") and status and not error:
            conn.execute(
                "UPDATE claims SET soap_status=?, soap_ref=COALESCE(NULLIF(?, ''), soap_ref), updated_at=? WHERE claim_id=?",
                (status, reference_number or "", now, claim_id),
            )


def list_audit_log(claim_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    with db_session() as conn:
        if claim_id:
            rows = conn.execute("SELECT * FROM audit_log WHERE claim_id=? ORDER BY id DESC LIMIT ?", (claim_id, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["before"] = json.loads(d.pop("before_json")) if d["before_json"] else None
            d["after"] = json.loads(d.pop("after_json")) if d["after_json"] else None
            out.append(d)
        return out


def save_eval_run(run_name: str, rules_version: str, metrics: Dict[str, Any], details: List[Dict[str, Any]]) -> int:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO eval_runs (run_name, rules_version, metrics_json, details_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (run_name, rules_version, json.dumps(metrics), json.dumps(details), utc_now_iso()),
        )
        return int(cur.lastrowid)


def list_eval_runs(limit: int = 10) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM eval_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json"))
            d["details"] = json.loads(d.pop("details_json"))
            out.append(d)
        return out


def get_dashboard_metrics() -> Dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM claims").fetchall()
        total = len(rows)
        by_status: Dict[str, int] = {}
        by_decision: Dict[str, int] = {}
        by_type: Dict[str, int] = {}
        by_version: Dict[str, int] = {}
        fraud_count = 0
        override_count = 0
        total_billed = 0
        total_payable = 0
        latencies_sec: List[float] = []
        costs_inr: List[float] = []
        for r in rows:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
            if r["decision"]:
                by_decision[r["decision"]] = by_decision.get(r["decision"], 0) + 1
            if r["claim_type"]:
                by_type[r["claim_type"]] = by_type.get(r["claim_type"], 0) + 1
            if r["rules_version"]:
                by_version[r["rules_version"]] = by_version.get(r["rules_version"], 0) + 1
            if r["fraud_flags_json"] and r["fraud_flags_json"] != "[]":
                fraud_count += 1
            if r["overridden"]:
                override_count += 1
            if r["total_billed"]:
                total_billed += int(r["total_billed"])
            if r["payable_amount"]:
                total_payable += int(r["payable_amount"])
            t = json.loads(r["timings_json"] or "{}")
            if t.get("total_ms"):
                latencies_sec.append(float(t["total_ms"]) / 1000.0)
            if r["cost_inr"] is not None:
                costs_inr.append(float(r["cost_inr"]))

        avg_latency = round(sum(latencies_sec) / len(latencies_sec), 2) if latencies_sec else 0.0
        avg_cost = round(sum(costs_inr) / len(costs_inr), 3) if costs_inr else 0.0
        audit_count = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        soap_count = conn.execute("SELECT COUNT(*) FROM soap_submissions").fetchone()[0]
        return {
            "total_claims": total,
            "by_status": by_status,
            "by_decision": by_decision,
            "by_claim_type": by_type,
            "by_rules_version": by_version,
            "fraud_flagged_claims": fraud_count,
            "overridden_claims": override_count,
            "total_billed_inr": total_billed,
            "total_payable_inr": total_payable,
            "avg_processing_sec": avg_latency,
            "baseline_turnaround_days": 4.0,
            "avg_cost_per_claim_inr": avg_cost,
            "audit_events": audit_count,
            "soap_events": soap_count,
        }
