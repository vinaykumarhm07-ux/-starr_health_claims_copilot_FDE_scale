"""Dual-backend persistence layer (PostgreSQL when DATABASE_URL is set, SQLite WAL otherwise).

Enables permanent zero-cost persistence on ephemeral hosts (e.g. Render Free + Neon Free Postgres)
while keeping zero-config SQLite for local dev, Docker Compose, and unit tests.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set

from .config import DATABASE_URL, DB_PATH, SEED_INDEX_PATH

USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sql(query: str) -> str:
    """Translate '?' positional placeholders to '%s' when targeting PostgreSQL."""
    return query.replace("?", "%s") if USE_POSTGRES else query


def _get_conn():
    conn = getattr(_local, "conn", None)
    if USE_POSTGRES:
        if conn is None or conn.closed:
            conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=False)
            _local.conn = conn
        return conn
    if conn is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        _local.conn = conn
    return conn


def _reset_conn() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _local.conn = None


@contextmanager
def db_session():
    if USE_POSTGRES:
        # Retry once transparently if serverless Postgres (e.g. Neon) closed an idle connection
        for attempt in range(2):
            conn = _get_conn()
            try:
                yield conn
                conn.commit()
                return
            except psycopg.OperationalError:
                _reset_conn()
                if attempt == 1:
                    raise
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    _reset_conn()
                raise
    else:
        conn = _get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _exec(conn, query: str, params: Sequence[Any] = ()):
    return conn.execute(_sql(query), params)


def _fetchone(conn, query: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    row = _exec(conn, query, params).fetchone()
    return dict(row) if row is not None else None


def _fetchall(conn, query: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    return [dict(r) for r in _exec(conn, query, params).fetchall()]


def init_db() -> None:
    global _initialized
    with _init_lock:
        if _initialized:
            return
        pk = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
        statements = [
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
                cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                overridden INTEGER NOT NULL DEFAULT 0,
                override_reason TEXT,
                override_actor TEXT,
                soap_status TEXT,
                soap_ref TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                ready_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS claim_pages (
                page_id TEXT PRIMARY KEY,
                claim_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                page_type TEXT NOT NULL,
                page_type_confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                language TEXT NOT NULL DEFAULT 'eng',
                ocr_confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                ocr_text TEXT NOT NULL DEFAULT '',
                sha256_hash TEXT NOT NULL DEFAULT '',
                phash TEXT NOT NULL DEFAULT '',
                bill_no TEXT,
                gstin TEXT,
                printed_total DOUBLE PRECISION,
                extracted_fields_json TEXT NOT NULL DEFAULT '{}',
                image_path TEXT NOT NULL,
                source_path TEXT NOT NULL,
                is_intra_claim_dup INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_pages_claim ON claim_pages(claim_id)",
            "CREATE INDEX IF NOT EXISTS idx_pages_billno ON claim_pages(bill_no)",
            "CREATE INDEX IF NOT EXISTS idx_pages_sha ON claim_pages(sha256_hash)",
            f"""
            CREATE TABLE IF NOT EXISTS claim_lines (
                id {pk},
                claim_id TEXT NOT NULL,
                line_order INTEGER NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                billed_amount DOUBLE PRECISION NOT NULL,
                non_payable_deduction DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                proportionate_deduction DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                ratio DOUBLE PRECISION NOT NULL DEFAULT 1.0,
                payable_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                clause TEXT,
                reason TEXT,
                source_page_id TEXT,
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS soap_submissions (
                id {pk},
                claim_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                action TEXT NOT NULL,
                decision TEXT,
                payable_amount INTEGER,
                remarks TEXT,
                status TEXT NOT NULL,
                reference_number TEXT,
                latency_ms DOUBLE PRECISION,
                response_json TEXT NOT NULL DEFAULT '{{}}',
                error TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS audit_log (
                id {pk},
                claim_id TEXT,
                actor TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'system',
                event_type TEXT NOT NULL,
                summary TEXT NOT NULL,
                before_json TEXT,
                after_json TEXT,
                reason TEXT,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_audit_claim ON audit_log(claim_id)",
            "CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(created_at DESC)",
            f"""
            CREATE TABLE IF NOT EXISTS eval_runs (
                id {pk},
                run_name TEXT NOT NULL,
                rules_version TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS seed_batches (
                batch_number INTEGER PRIMARY KEY,
                claim_ids_json TEXT NOT NULL,
                count INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ]
        with db_session() as conn:
            for stmt in statements:
                conn.execute(stmt)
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
        _exec(
            conn,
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


def _row_to_claim_dict(row: Dict[str, Any], include_heavy: bool = True) -> Dict[str, Any]:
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
        existing = _fetchone(conn, "SELECT claim_id FROM claims WHERE claim_id = ?", (claim_id,))
        if existing:
            _exec(
                conn,
                """
                UPDATE claims SET policy_number=?, network=?, source=?, status='queued',
                progress=0, current_step='Queued', error=NULL, updated_at=?
                WHERE claim_id=?
                """,
                (policy_number, net_val, source, now, claim_id),
            )
        else:
            _exec(
                conn,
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
            _exec(
                conn,
                "UPDATE claims SET status=?, progress=?, current_step=?, error=?, retries=?, updated_at=? WHERE claim_id=?",
                (status, progress, step, error, retries, now, claim_id),
            )
        else:
            _exec(
                conn,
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
        _exec(conn, "DELETE FROM claim_pages WHERE claim_id=?", (claim_id,))
        _exec(conn, "DELETE FROM claim_lines WHERE claim_id=?", (claim_id,))

        for p in pages:
            _exec(
                conn,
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
            _exec(
                conn,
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

        _exec(
            conn,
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
        row = _fetchone(conn, "SELECT * FROM claims WHERE claim_id=?", (claim_id,))
        if not row:
            return None
        claim = _row_to_claim_dict(row, include_heavy=True)
        pages = [
            {
                **pr,
                "extracted_fields": json.loads(pr["extracted_fields_json"] or "{}"),
                "is_intra_claim_dup": bool(pr["is_intra_claim_dup"]),
            }
            for pr in _fetchall(conn, "SELECT * FROM claim_pages WHERE claim_id=? ORDER BY filename, page_number", (claim_id,))
        ]
        for p in pages:
            p.pop("extracted_fields_json", None)
        lines = _fetchall(conn, "SELECT * FROM claim_lines WHERE claim_id=? ORDER BY line_order", (claim_id,))
        soap_hist = [
            {**sr, "response": json.loads(sr["response_json"] or "{}")}
            for sr in _fetchall(conn, "SELECT * FROM soap_submissions WHERE claim_id=? ORDER BY id DESC", (claim_id,))
        ]
        for s in soap_hist:
            s.pop("response_json", None)
        audits = [
            {
                **ar,
                "before": json.loads(ar["before_json"]) if ar["before_json"] else None,
                "after": json.loads(ar["after_json"]) if ar["after_json"] else None,
            }
            for ar in _fetchall(conn, "SELECT * FROM audit_log WHERE claim_id=? ORDER BY id DESC LIMIT 100", (claim_id,))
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
        like_op = "ILIKE" if USE_POSTGRES else "LIKE"
        clauses.append(f"(claim_id {like_op} ? OR patient_name {like_op} ? OR policy_number {like_op} ? OR diagnosis {like_op} ?)")
        like = f"%{search}%"
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with db_session() as conn:
        rows = _fetchall(conn, f"SELECT * FROM claims {where} ORDER BY created_at DESC LIMIT ?", params)
        return [_row_to_claim_dict(r, include_heavy=False) for r in rows]


def get_existing_claim_ids() -> Set[str]:
    with db_session() as conn:
        rows = _fetchall(conn, "SELECT claim_id FROM claims")
        return {r["claim_id"] for r in rows}


def list_incomplete_seed_claims() -> List[Dict[str, Any]]:
    """Return dataset-seeded claims stuck in queued/processing (for automatic restart recovery)."""
    with db_session() as conn:
        return _fetchall(
            conn,
            "SELECT claim_id, policy_number, network FROM claims WHERE source='seed' AND status IN ('queued', 'processing') ORDER BY claim_id",
        )


def record_seed_batch(claim_ids: List[str]) -> int:
    with db_session() as conn:
        row = _fetchone(conn, "SELECT COALESCE(MAX(batch_number), 0) AS max_b FROM seed_batches")
        next_b = int(row["max_b"] if row else 0) + 1
        _exec(
            conn,
            "INSERT INTO seed_batches (batch_number, claim_ids_json, count, created_at) VALUES (?, ?, ?, ?)",
            (next_b, json.dumps(claim_ids), len(claim_ids), utc_now_iso()),
        )
        return next_b


def list_seed_batches(limit: int = 20) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = _fetchall(conn, "SELECT * FROM seed_batches ORDER BY batch_number DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            out.append(
                {
                    "batch_number": int(r["batch_number"]),
                    "claim_ids": json.loads(r["claim_ids_json"] or "[]"),
                    "count": int(r["count"]),
                    "created_at": r["created_at"],
                }
            )
        return out


def get_seed_status(batch_size: int = 10) -> Dict[str, Any]:
    """Compute exact dataset batch loading progress by inspecting claims already in DB."""
    if not SEED_INDEX_PATH.exists():
        return {
            "total_dataset_claims": 0,
            "loaded_count": 0,
            "remaining_count": 0,
            "last_batch_number": 0,
            "next_batch_claim_ids": [],
            "batches": [],
        }
    idx = json.loads(SEED_INDEX_PATH.read_text(encoding="utf-8"))
    existing = get_existing_claim_ids()
    loaded = [c["claim_id"] for c in idx if c["claim_id"] in existing]
    remaining = [c["claim_id"] for c in idx if c["claim_id"] not in existing]
    batches = list_seed_batches(limit=20)
    last_batch_no = batches[0]["batch_number"] if batches else 0
    return {
        "total_dataset_claims": len(idx),
        "loaded_count": len(loaded),
        "remaining_count": len(remaining),
        "last_batch_number": last_batch_no,
        "next_batch_claim_ids": remaining[: max(1, min(60, batch_size))],
        "batches": batches,
    }


def get_other_claim_bill_signatures(exclude_claim_id: str) -> List[Dict[str, Any]]:
    with db_session() as conn:
        return _fetchall(
            conn,
            """
            SELECT p.claim_id, p.page_id, p.filename, p.bill_no, p.gstin, p.printed_total,
                   p.sha256_hash, p.phash, p.ocr_text, c.patient_name
            FROM claim_pages p
            JOIN claims c ON c.claim_id = p.claim_id
            WHERE p.claim_id != ? AND p.page_type = 'bill'
            """,
            (exclude_claim_id,),
        )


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
        _exec(
            conn,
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
            _exec(
                conn,
                "UPDATE claims SET soap_status=?, soap_ref=COALESCE(NULLIF(?, ''), soap_ref), updated_at=? WHERE claim_id=?",
                (status, reference_number or "", now, claim_id),
            )


def list_audit_log(claim_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    with db_session() as conn:
        if claim_id:
            rows = _fetchall(conn, "SELECT * FROM audit_log WHERE claim_id=? ORDER BY id DESC LIMIT ?", (claim_id, limit))
        else:
            rows = _fetchall(conn, "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["before"] = json.loads(d.pop("before_json")) if d["before_json"] else None
            d["after"] = json.loads(d.pop("after_json")) if d["after_json"] else None
            out.append(d)
        return out


def save_eval_run(run_name: str, rules_version: str, metrics: Dict[str, Any], details: List[Dict[str, Any]]) -> int:
    with db_session() as conn:
        if USE_POSTGRES:
            row = _fetchone(
                conn,
                "INSERT INTO eval_runs (run_name, rules_version, metrics_json, details_json, created_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
                (run_name, rules_version, json.dumps(metrics), json.dumps(details), utc_now_iso()),
            )
            return int(row["id"]) if row else 0
        cur = _exec(
            conn,
            "INSERT INTO eval_runs (run_name, rules_version, metrics_json, details_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (run_name, rules_version, json.dumps(metrics), json.dumps(details), utc_now_iso()),
        )
        return int(cur.lastrowid)


def list_eval_runs(limit: int = 10) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = _fetchall(conn, "SELECT * FROM eval_runs ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json"))
            d["details"] = json.loads(d.pop("details_json"))
            out.append(d)
        return out


def get_dashboard_metrics() -> Dict[str, Any]:
    with db_session() as conn:
        rows = _fetchall(conn, "SELECT * FROM claims")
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
        audit_count = _fetchone(conn, "SELECT COUNT(*) AS cnt FROM audit_log")["cnt"]
        soap_count = _fetchone(conn, "SELECT COUNT(*) AS cnt FROM soap_submissions")["cnt"]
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
            "audit_events": int(audit_count),
            "soap_events": int(soap_count),
        }
