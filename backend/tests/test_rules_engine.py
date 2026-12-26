"""Unit tests for M3 deterministic rules, M7 change request (1 Jan 2027 cut-off, day-care, non-network co-pay cap), M4 fraud signals, and M6 SOAP fault handling."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fraud import detect_fraud_signals
from app.rules_engine import adjudicate_claim, detect_claim_type, select_rules_version
from app.soap_client import SoapFaultError, StarrSoapClient


def _smart_policy(si=500000, age=45, start="2022-01-01"):
    return {
        "PolicyNumber": "STH2400001",
        "Plan": "SMART",
        "MemberName": "Test Patient",
        "Age": age,
        "DateOfBirth": f"{2026 - age}-01-01",
        "SumInsured": si,
        "FirstPolicyStartDate": start,
    }


def _family_policy(si=500000, age=40, start="2022-01-01"):
    return {
        "PolicyNumber": "STH2400002",
        "Plan": "FAMILY",
        "MemberName": "Family Member",
        "Age": age,
        "DateOfBirth": f"{2026 - age}-01-01",
        "SumInsured": si,
        "FirstPolicyStartDate": start,
    }


def _senior_policy(si=500000, age=68, start="2022-01-01"):
    return {
        "PolicyNumber": "STH2400003",
        "Plan": "SENIOR",
        "MemberName": "Senior Member",
        "Age": age,
        "DateOfBirth": f"{2026 - age}-01-01",
        "SumInsured": si,
        "FirstPolicyStartDate": start,
    }


# ---------------- M7 Version Cut-off Tests ----------------


def test_rules_version_cutoff_2027_01_01():
    assert select_rules_version("2026-12-31") == "v2026.1"
    assert select_rules_version("2027-01-01") == "v2027.1"
    assert select_rules_version("2027-03-15") == "v2027.1"
    assert select_rules_version(None) == "v2026.1"


# ---------------- M7 Day-Care Procedure Tests ----------------


def test_daycare_detection_by_text_and_same_day():
    ct1, _ = detect_claim_type("2027-01-10", "2027-01-11", discharge_text="Admitted for day-care chemotherapy.")
    assert ct1 == "daycare"
    ct2, _ = detect_claim_type("2027-01-10", "2027-01-10", discharge_text="Routine discharge.")
    assert ct2 == "daycare"
    ct3, _ = detect_claim_type("2027-01-10", "2027-01-13", discharge_text="Inpatient dengue management.")
    assert ct3 == "inpatient"


def test_daycare_waives_room_rent_after_2027_only():
    lines = [
        {"description": "Room rent", "amount": 10000},
        {"description": "Nursing charges", "amount": 2000},
        {"description": "Surgeon fees", "amount": 20000},
        {"description": "Pharmacy", "amount": 5000},
        {"description": "Gloves", "amount": 500},  # Clause 5.1 still non-payable!
    ]
    room = {"description": "Day care suite @ Rs 10,000/day x 1", "rate_per_day": 10000, "is_icu": False}

    # Pre-2027 (v2026.1): room-rent cap applies (limit 5000 vs 10000 -> 50% ratio)
    res_old = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(si=500000),
        admission_date="2026-12-31",
        discharge_date="2026-12-31",
        diagnosis="Lithotripsy for kidney stones",
        discharge_text="Day care procedure",
        room_info=room,
        network=True,
    )
    assert res_old["rules_version"] == "v2026.1"
    assert res_old["daycare_waiver_applied"] is False
    # (10000+2000+20000)*0.5 + 5000 = 21000 (gloves excluded)
    assert res_old["payable_amount"] == 21000

    # Post-2027 (v2027.1): room-rent & proportionate deduction waived; gloves still excluded
    res_new = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(si=500000),
        admission_date="2027-01-01",
        discharge_date="2027-01-01",
        diagnosis="Lithotripsy for kidney stones",
        discharge_text="Day care procedure",
        room_info=room,
        network=True,
    )
    assert res_new["rules_version"] == "v2027.1"
    assert res_new["claim_type"] == "daycare"
    assert res_new["daycare_waiver_applied"] is True
    assert res_new["payable_amount"] == 37000
    assert "day-care" in res_new["reason"].lower()


def test_daycare_still_applies_cataract_sublimit():
    lines = [
        {"description": "Room rent", "amount": 12000},
        {"description": "Surgeon fees", "amount": 45000},
        {"description": "Implants", "amount": 25000},
    ]
    res = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(si=500000, age=50),
        admission_date="2027-02-10",
        discharge_date="2027-02-10",
        diagnosis="Cataract",
        discharge_text="Day-care phacoemulsification",
        room_info={"rate_per_day": 12000},
        network=True,
    )
    assert res["claim_type"] == "daycare"
    assert res["payable_amount"] == 40000  # Smart cataract sub-limit still enforced


# ---------------- M7 Non-Network Co-Pay & 30% Cap Tests ----------------


def test_senior_non_network_copay_capped_at_30_percent_exact_example():
    """Brief example: Senior plan, non-network, INR 50,000 payable -> 20%+15%=35% capped at 30% -> INR 35,000."""
    lines = [{"description": "Pharmacy", "amount": 50000}]
    res = adjudicate_claim(
        line_items=lines,
        policy=_senior_policy(),
        admission_date="2027-01-15",
        discharge_date="2027-01-18",
        diagnosis="Pneumonia",
        network=False,
    )
    assert res["rules_version"] == "v2027.1"
    assert res["copay"]["age_rate"] == 0.20
    assert res["copay"]["non_network_rate"] == 0.15
    assert res["copay"]["effective_rate"] == 0.30
    assert res["copay"]["capped_at_30"] is True
    assert res["payable_amount"] == 35000


def test_non_network_not_applied_before_2027():
    lines = [{"description": "Pharmacy", "amount": 50000}]
    res = adjudicate_claim(
        line_items=lines,
        policy=_senior_policy(),
        admission_date="2026-12-31",
        discharge_date="2027-01-03",
        diagnosis="Pneumonia",
        network=False,
    )
    assert res["rules_version"] == "v2026.1"
    assert res["copay"]["non_network_rate"] == 0.0
    assert res["copay"]["effective_rate"] == 0.20
    assert res["payable_amount"] == 40000


def test_smart_61_plus_non_network_stacks_to_25_percent():
    lines = [{"description": "Pharmacy", "amount": 40000}]
    res = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(age=65),
        admission_date="2027-02-01",
        discharge_date="2027-02-04",
        diagnosis="Typhoid fever",
        network=False,
    )
    assert res["copay"]["age_rate"] == 0.10
    assert res["copay"]["non_network_rate"] == 0.15
    assert res["copay"]["effective_rate"] == 0.25
    assert res["copay"]["capped_at_30"] is False
    assert res["payable_amount"] == 30000


def test_family_non_network_15_percent_daycare_combined():
    lines = [
        {"description": "Room rent", "amount": 10000},
        {"description": "Surgeon fees", "amount": 30000},
        {"description": "Toiletries", "amount": 1000},
    ]
    res = adjudicate_claim(
        line_items=lines,
        policy=_family_policy(),
        admission_date="2027-01-20",
        discharge_date="2027-01-20",
        diagnosis="Tonsillectomy",
        discharge_text="Day care tonsillectomy",
        room_info={"rate_per_day": 10000},
        network=False,
    )
    assert res["claim_type"] == "daycare"
    assert res["daycare_waiver_applied"] is True
    # 40,000 after removing toiletries; 15% non-network co-pay -> 34,000
    assert res["payable_amount"] == 34000


# ---------------- M3 Core Rules Tests ----------------


def test_proportionate_deduction_matches_clm008_exact():
    lines = [
        {"description": "Room rent", "amount": 35000},
        {"description": "Nursing charges", "amount": 4000},
        {"description": "Doctor visit charges", "amount": 6000},
        {"description": "Pharmacy", "amount": 3100},
        {"description": "Diagnostics", "amount": 4400},
        {"description": "Consumables", "amount": 4100},
        {"description": "Cosmetic charges", "amount": 250},
        {"description": "Telephone charges", "amount": 400},
    ]
    res = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(si=500000, age=35),
        admission_date="2026-11-17",
        discharge_date="2026-11-22",
        diagnosis="Dengue fever",
        room_info={"rate_per_day": 7000},
        fraud_flags=[{"code": "total_mismatch", "title": "Bill total does not match its line items", "severity": "high"}],
    )
    assert res["payable_amount"] == 43743
    assert res["decision"] == "query"


def test_waiting_period_and_accident_exemption():
    lines = [{"description": "Pharmacy", "amount": 10000}]
    # Illness within 30 days -> reject
    r1 = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(start="2026-11-01"),
        admission_date="2026-11-15",
        discharge_date="2026-11-17",
        diagnosis="Dengue fever",
    )
    assert r1["decision"] == "reject"
    assert "3.1" in r1["policy_clauses"]

    # Fracture (accident) within 30 days -> waived!
    r2 = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(start="2026-11-01"),
        admission_date="2026-11-15",
        discharge_date="2026-11-17",
        diagnosis="Fracture of radius",
    )
    assert r2["decision"] == "approve"
    assert r2["payable_amount"] == 10000

    # Cataract within 24 months -> reject (clause 3.2)
    r3 = adjudicate_claim(
        line_items=lines,
        policy=_smart_policy(start="2025-06-01"),
        admission_date="2026-11-15",
        discharge_date="2026-11-16",
        diagnosis="Cataract",
    )
    assert r3["decision"] == "reject"
    assert "3.2" in r3["policy_clauses"]


# ---------------- M4 Fraud Detection Tests ----------------


def test_fraud_detector_catches_all_four_types():
    extracted = {
        "fields": {
            "patient_name": "Wrong Person",
            "admission_date": "2026-10-16",
            "discharge_date": "2026-10-14",
            "total_billed": 10000,
        },
        "extended": {
            "printed_total": 50000,
            "computed_total": 10000,
            "bill_date": "2026-10-14",
        },
        "line_items": [{"description": "Room rent", "amount": 10000}],
        "observations": [
            {
                "page_id": "p1",
                "filename": "bill.pdf",
                "page_type": "bill",
                "patient_name": "Wrong Person",
                "age": 72,
                "admission_date": "2026-10-16",
                "discharge_date": "2026-10-14",
            }
        ],
    }
    pages = [{"page_id": "p1", "page_type": "bill", "bill_no": "INV-999", "sha256_hash": "abc", "phash": "0000000000000000", "ocr_text": "bill content " * 10, "printed_total": 50000}]
    other_bills = [{"claim_id": "CLM_PREV", "filename": "old.pdf", "bill_no": "INV-999", "sha256_hash": "xyz", "phash": "ffffffffffffffff", "printed_total": 50000}]
    policy = {"MemberName": "Real Member", "Age": 35, "DateOfBirth": "1991-01-01"}

    flags = detect_fraud_signals(claim_id="CLM_NEW", pages=pages, extracted=extracted, policy=policy, other_claim_bills=other_bills)
    codes = {f["code"] for f in flags}
    assert codes == {"total_mismatch", "impossible_dates", "duplicate_bill", "name_age_mismatch"}


# ---------------- M6 SOAP Session Refresh on HTTP 500 Fault ----------------


def test_soap_session_expired_in_http_500_triggers_relogin(tmp_path):
    client = StarrSoapClient(cache_path=tmp_path / "cache.json")
    responses = [
        MagicMock(status_code=200, text='<Envelope><Body><LoginResponse><SessionToken>tok1</SessionToken></LoginResponse></Body></Envelope>'),
        MagicMock(status_code=500, text='<Envelope><Body><Fault><faultcode>SESSION_EXPIRED</faultcode><faultstring>expired</faultstring></Fault></Body></Envelope>'),
        MagicMock(status_code=200, text='<Envelope><Body><LoginResponse><SessionToken>tok2</SessionToken></LoginResponse></Body></Envelope>'),
        MagicMock(status_code=200, text='<Envelope><Body><GetClaimStatusResponse><Status>APPROVED</Status><ReferenceNumber>REF-1</ReferenceNumber><PayableAmount>50000</PayableAmount></GetClaimStatusResponse></Body></Envelope>'),
    ]
    mock_http = MagicMock()
    mock_http.__enter__.return_value = mock_http
    mock_http.post.side_effect = responses

    with patch("app.soap_client.httpx.Client", return_value=mock_http):
        res = client.get_claim_status("CLM001")
    assert res["status"] == "APPROVED"
    assert res["reference_number"] == "REF-1"
    assert client.stats["logins"] == 2
    assert client.stats["session_refreshes"] >= 1


def test_soap_core_system_busy_retries_case_insensitive(tmp_path):
    client = StarrSoapClient(cache_path=tmp_path / "cache2.json")
    responses = [
        MagicMock(status_code=200, text='<Envelope><Body><LoginResponse><SessionToken>tok1</SessionToken></LoginResponse></Body></Envelope>'),
        MagicMock(status_code=500, text='<Envelope><Body><Fault><faultcode>soapenv:Client</faultcode><faultstring>Core system busy, retry later</faultstring></Fault></Body></Envelope>'),
        MagicMock(status_code=200, text='<Envelope><Body><GetClaimStatusResponse><Status>READY</Status><ReferenceNumber>REF-2</ReferenceNumber><PayableAmount>56080</PayableAmount></GetClaimStatusResponse></Body></Envelope>'),
    ]
    mock_http = MagicMock()
    mock_http.__enter__.return_value = mock_http
    mock_http.post.side_effect = responses

    with patch("app.soap_client.httpx.Client", return_value=mock_http), patch("app.soap_client.time.sleep"):
        res = client.get_claim_status("CLM014")
    assert res["status"] == "READY"
    assert res["reference_number"] == "REF-2"
    assert client.stats["retries"] == 1
