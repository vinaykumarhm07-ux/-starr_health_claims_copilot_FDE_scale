"""End-to-end production-path M7 verification + API security tests.

Generates IMAGE-ONLY scanned PDFs (no embedded text layer, forcing real Tesseract OCR)
and executes the FULL HTTP pipeline:
  POST /api/claims/upload -> async worker -> OpenCV -> Tesseract OCR -> extraction
  -> fraud checks -> rules_engine.adjudicate_claim -> DB -> GET /api/eval/claims/{id}
  -> PATCH /api/claims/{id}/network re-adjudication.

Also tests SSRF protection, path traversal blocking, upload validation, security headers,
private cache headers, and optional fail-closed API key authentication.
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Tuple

import pymupdf
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Isolate test DB from repo runtime_data
_TMP_DIR = tempfile.mkdtemp(prefix="starr_e2e_")
os.environ["STARR_DATA_DIR"] = _TMP_DIR
os.environ["STARR_DB_PATH"] = os.path.join(_TMP_DIR, "e2e.db")
os.environ["ENABLE_EVAL_HOOK"] = "true"
os.environ["ENABLE_V2027_RULES"] = "true"
os.environ.pop("DATABASE_URL", None)

from app import db, main  # noqa: E402


def _make_scanned_pdf(lines: List[str]) -> bytes:
    """Create an IMAGE-ONLY scanned PDF (no embedded text layer) to force real OCR."""
    src = pymupdf.open()
    page = src.new_page(width=595, height=842)
    y = 60
    for ln in lines:
        if ln == "---":
            page.draw_line((45, y), (550, y), width=1)
            y += 14
            continue
        is_title = ln.isupper() and len(ln) > 4 and not ln.startswith("TOTAL")
        page.insert_text((50, y), ln, fontsize=15 if is_title else 12, fontname="helv")
        y += 24 if is_title else 19
    pix = page.get_pixmap(dpi=200, alpha=False)
    img_bytes = pix.tobytes("png")
    src.close()

    out = pymupdf.open()
    op = out.new_page(width=595, height=842)
    op.insert_image(op.rect, stream=img_bytes)
    pdf_bytes = out.tobytes()
    out.close()
    return pdf_bytes


def _build_claim_docs(
    *,
    patient: str,
    age: int,
    sex: str,
    dob: str,
    policy_no: str,
    plan: str,
    si: int,
    adm_date: str,
    dis_date: str,
    diagnosis: str,
    procedure: str,
    course_text: str,
    room_desc: str,
    items: List[Tuple[str, float]],
) -> List[Tuple[str, bytes, str]]:
    total = sum(v for _, v in items)
    bill_lines = [
        "STARR DEMO HOSPITAL",
        "Bengaluru | GSTIN 29AAACS1234Q1Z5",
        "FINAL BILL / INVOICE",
        f"Bill No: DEM/{adm_date[:4]}/{policy_no[-4:]}",
        f"Bill Date: {dis_date}",
        f"Patient: {patient}",
        f"Age / Sex: {age} / {sex}",
        f"Policy No: {policy_no}",
        f"Admitted: {adm_date}",
        f"Discharged: {dis_date}",
        f"Room: {room_desc}",
        "---",
        "Particulars                              Amount (Rs)",
    ]
    for desc, amt in items:
        bill_lines.append(f"{desc:<38s} {amt:,.2f}")
    bill_lines.append("---")
    bill_lines.append(f"{'TOTAL':<38s} {total:,.2f}")

    dc_lines = [
        "STARR DEMO HOSPITAL",
        "DISCHARGE SUMMARY",
        f"Name: {patient}",
        f"Age: {age} years",
        f"Sex: {sex}",
        f"IP No: IP{policy_no[-4:]}",
        f"Date of admission: {adm_date}",
        f"Date of discharge: {dis_date}",
        f"Diagnosis: {diagnosis}",
        f"Procedure: {procedure}",
        "Treating doctor: Dr. R. Sharma",
        "Course in hospital:",
        course_text,
    ]

    id_lines = [
        "STARR HEALTH INSURANCE",
        f"Member: {patient}",
        f"Policy No: {policy_no}",
        f"Plan: {plan}",
        f"DOB: {dob}",
        f"Sum insured: Rs {si:,}",
    ]

    return [
        ("bill.pdf", _make_scanned_pdf(bill_lines), "application/pdf"),
        ("discharge.pdf", _make_scanned_pdf(dc_lines), "application/pdf"),
        ("member_id.pdf", _make_scanned_pdf(id_lines), "application/pdf"),
    ]


def _wait_ready(client: TestClient, claim_id: str, timeout_s: float = 45.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"/api/eval/claims/{claim_id}")
        assert r.status_code == 200
        body = r.json()
        if body["status"] in ("ready", "failed"):
            assert body["status"] == "ready", f"{claim_id} failed: {body}"
            return body
        time.sleep(0.5)
    raise AssertionError(f"{claim_id} did not finish within {timeout_s}s")


@pytest.fixture(scope="module")
def client():
    db.init_db()
    with TestClient(main.app) as c:
        yield c


def test_e2e_prod_m7_cutoff_2026_12_31(client):
    """Pre-2027 admission stays on v2026.1: NO day-care waiver, NO non-network 15% co-pay."""
    docs = _build_claim_docs(
        patient="Cut Off Tester",
        age=68,
        sex="M",
        dob="1958-01-01",
        policy_no="STH26M7001",
        plan="Starr Senior Care",
        si=500000,
        adm_date="2026-12-31",
        dis_date="2026-12-31",
        diagnosis="Lithotripsy kidney stones",
        procedure="Day-care ESWL",
        course_text="Day care lithotripsy completed and discharged same day.",
        room_desc="Single room @ Rs 10,000/day x 1",
        items=[("Room rent", 10000), ("Surgeon fees", 20000), ("Pharmacy", 5000), ("Gloves", 500)],
    )
    up = client.post(
        "/api/claims/upload",
        data={"claim_id": "PROD-M7-CUTOFF", "policy_number": "STH26M7001", "network": "false"},
        files=[("files", d) for d in docs],
    )
    assert up.status_code == 200
    ev = _wait_ready(client, "PROD-M7-CUTOFF")
    detail = client.get("/api/claims/PROD-M7-CUTOFF").json()

    assert detail["rules_version"] == "v2026.1"
    assert detail["adjudication"]["daycare_waiver_applied"] is False
    assert detail["adjudication"]["copay"]["non_network_rate"] == 0.0
    assert detail["adjudication"]["copay"]["effective_rate"] == 0.20
    # Senior room limit=5000 vs 10000 => ratio 0.5: (10000+20000)*0.5 + 5000 = 20000; 20% age co-pay => 16000
    assert ev["result"]["payable_amount"] == 16000
    assert ev["result"]["decision"] == "partial"


def test_e2e_prod_m7_daycare_2027_waives_room_rent(client):
    """Post-2027 day-care waives room-rent cap (4.1/4.2) while preserving clause 5.1 non-payables."""
    docs = _build_claim_docs(
        patient="Day Care Tester",
        age=45,
        sex="F",
        dob="1981-05-10",
        policy_no="STH27M7002",
        plan="Starr Smart Health",
        si=500000,
        adm_date="2027-01-10",
        dis_date="2027-01-10",
        diagnosis="Lithotripsy",
        procedure="Day-care lithotripsy",
        course_text="Admitted for day-care lithotripsy and discharged stable same day.",
        room_desc="Single room @ Rs 10,000/day x 1",
        items=[("Room rent", 10000), ("Nursing charges", 2000), ("Surgeon fees", 20000), ("Pharmacy", 5000), ("Gloves", 500)],
    )
    up = client.post(
        "/api/claims/upload",
        data={"claim_id": "PROD-M7-DAYCARE", "policy_number": "STH27M7002", "network": "true"},
        files=[("files", d) for d in docs],
    )
    assert up.status_code == 200
    ev = _wait_ready(client, "PROD-M7-DAYCARE")
    detail = client.get("/api/claims/PROD-M7-DAYCARE").json()

    assert detail["rules_version"] == "v2027.1"
    assert ev["result"]["claim_type"] == "daycare"
    assert detail["adjudication"]["daycare_waiver_applied"] is True
    assert ev["result"]["payable_amount"] == 37000  # Gloves 500 still deducted!
    assert "day-care" in detail["adjudication"]["reason"].lower()


def test_e2e_prod_m7_non_network_senior_30_cap_and_live_toggle(client):
    """Senior non-network v2027.1 caps 20%+15%=35% at 30% (INR 35,000), toggling to network updates to INR 40,000."""
    docs = _build_claim_docs(
        patient="Senior Nonnet Tester",
        age=68,
        sex="M",
        dob="1958-01-01",
        policy_no="STH27M7003",
        plan="Starr Senior Care",
        si=500000,
        adm_date="2027-01-15",
        dis_date="2027-01-18",
        diagnosis="Pneumonia",
        procedure="Medical management",
        course_text="Inpatient management of pneumonia for 3 days.",
        room_desc="Single room @ Rs 5,000/day x 3",
        items=[("Room rent", 15000), ("Pharmacy", 35000)],
    )
    up = client.post(
        "/api/claims/upload",
        data={"claim_id": "PROD-M7-NONNET", "policy_number": "STH27M7003", "network": "false"},
        files=[("files", d) for d in docs],
    )
    assert up.status_code == 200
    ev = _wait_ready(client, "PROD-M7-NONNET")
    detail = client.get("/api/claims/PROD-M7-NONNET").json()

    assert detail["rules_version"] == "v2027.1"
    assert ev["result"]["claim_type"] == "inpatient"
    assert detail["adjudication"]["copay"]["capped_at_30"] is True
    assert detail["adjudication"]["copay"]["effective_rate"] == 0.30
    assert ev["result"]["payable_amount"] == 35000

    # Live toggle to Network -> drops 15% surcharge, payable jumps to INR 40,000
    t1 = client.patch("/api/claims/PROD-M7-NONNET/network", json={"network": True})
    assert t1.status_code == 200
    assert t1.json()["payable_amount"] == 40000
    assert t1.json()["adjudication"]["copay"]["effective_rate"] == 0.20

    # Toggle back to Non-network -> INR 35,000 again
    t2 = client.patch("/api/claims/PROD-M7-NONNET/network", json={"network": False})
    assert t2.status_code == 200
    assert t2.json()["payable_amount"] == 35000


def test_e2e_prod_m7_daycare_plus_non_network_combined(client):
    """Combined v2027.1 day-care + non-network on Family plan: room-rent waived, 15% co-pay -> INR 34,000."""
    docs = _build_claim_docs(
        patient="Combined Tester",
        age=32,
        sex="F",
        dob="1994-03-01",
        policy_no="STH27M7004",
        plan="Starr Family Floater",
        si=500000,
        adm_date="2027-01-20",
        dis_date="2027-01-20",
        diagnosis="Tonsillectomy",
        procedure="Day care tonsillectomy",
        course_text="Day care tonsillectomy completed same day.",
        room_desc="Single room @ Rs 10,000/day x 1",
        items=[("Room rent", 10000), ("Surgeon fees", 30000), ("Toiletries", 1000)],
    )
    up = client.post(
        "/api/claims/upload",
        data={"claim_id": "PROD-M7-BOTH", "policy_number": "STH27M7004", "network": "false"},
        files=[("files", d) for d in docs],
    )
    assert up.status_code == 200
    ev = _wait_ready(client, "PROD-M7-BOTH")
    detail = client.get("/api/claims/PROD-M7-BOTH").json()

    assert detail["rules_version"] == "v2027.1"
    assert ev["result"]["claim_type"] == "daycare"
    assert detail["adjudication"]["daycare_waiver_applied"] is True
    assert detail["adjudication"]["copay"]["non_network_rate"] == 0.15
    assert ev["result"]["payable_amount"] == 34000


# ---------------- Security Controls Tests ----------------


def test_security_ssrf_and_traversal_blocked(client):
    for bad_url in [
        "http://127.0.0.1:8000/api/health",
        "http://localhost:8000/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal.pdf",
        "file:///etc/passwd",
    ]:
        r = client.post(
            "/api/eval/claims",
            json={"claim_id": "SSRF-TEST", "policy_number": "STH1", "files": [bad_url], "network": True},
        )
        assert r.status_code == 400, f"Should block SSRF URL {bad_url}, got {r.status_code}: {r.text}"

    r_trav = client.post(
        "/api/eval/claims",
        json={"claim_id": "../evil", "policy_number": "STH1", "files": ["https://example.com/a.pdf"], "network": True},
    )
    assert r_trav.status_code == 400

    r_ext = client.post(
        "/api/claims/upload",
        data={"claim_id": "BAD-EXT", "policy_number": "STH1"},
        files=[("files", ("malware.sh", b"#!/bin/sh", "text/plain"))],
    )
    assert r_ext.status_code == 400


def test_security_headers_and_private_cache(client):
    r = client.get("/api/claims")
    assert r.status_code == 200
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert "no-store" in r.headers.get("cache-control", "")

    # Claim document image must NOT be marked public
    d = client.get("/api/claims/PROD-M7-DAYCARE").json()
    pid = d["pages"][0]["page_id"]
    ri = client.get(f"/api/claims/PROD-M7-DAYCARE/pages/{pid}/image")
    assert ri.status_code == 200
    assert "private" in ri.headers.get("cache-control", "")
    assert "public" not in ri.headers.get("cache-control", "")


def test_optional_api_key_auth_fail_closed(client, monkeypatch):
    monkeypatch.setattr(main, "WORKBENCH_API_KEY", "wb-secret-123")
    monkeypatch.setattr(main, "EVAL_HOOK_TOKEN", "eval-secret-456")

    # Health remains public without leaking secrets
    rh = client.get("/api/health")
    assert rh.status_code == 200
    assert rh.json()["auth_enabled"] is True
    assert rh.json()["eval_hook_auth_enabled"] is True

    # Workbench endpoints reject missing/wrong key
    assert client.get("/api/claims").status_code == 401
    assert client.get("/api/claims", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/claims", headers={"X-API-Key": "wb-secret-123"}).status_code == 200
    assert client.get("/api/claims", headers={"Authorization": "Bearer wb-secret-123"}).status_code == 200

    # Eval hook enforces separate EVAL_HOOK_TOKEN
    assert client.get("/api/eval/claims/PROD-M7-DAYCARE").status_code == 401
    assert client.get("/api/eval/claims/PROD-M7-DAYCARE", headers={"X-API-Key": "wb-secret-123"}).status_code == 401
    assert client.get("/api/eval/claims/PROD-M7-DAYCARE", headers={"Authorization": "Bearer eval-secret-456"}).status_code == 200
