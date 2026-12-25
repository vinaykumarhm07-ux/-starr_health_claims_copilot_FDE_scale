"""Fraud and document-quality signal detector (M4, Clause 7.4).

Detects the 4 required fraud flag codes:
  - duplicate_bill       (cross-claim duplicate bill by bill_no, SHA-256 text hash, or perceptual dHash)
  - impossible_dates     (discharge before admission, bill date before admission, conflicting dates across docs)
  - total_mismatch       (printed TOTAL != sum of extracted line items)
  - name_age_mismatch    (patient name or age/DOB inconsistent across claim documents or SOAP core policy)
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional

from .ingestion import hamming_distance_hex
from .rules_engine import parse_iso_date


def _norm_name(name: Optional[str]) -> str:
    if not name:
        return ""
    return re.sub(r"[^a-z ]", "", name.lower()).strip()


def _names_conflict(a: str, b: str) -> bool:
    """Return True only for clear patient name mismatches (ignores minor OCR typos)."""
    ta = [t for t in a.split() if len(t) >= 2]
    tb = [t for t in b.split() if len(t) >= 2]
    if not ta or not tb:
        return False
    # Exact or subset match
    if set(ta) == set(tb) or set(ta).issubset(set(tb)) or set(tb).issubset(set(ta)):
        return False
    # Check character similarity using simple Levenshtein-like ratio via SequenceMatcher
    from difflib import SequenceMatcher
    sim = SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    return sim < 0.72


def _age_from_dob(dob_str: Optional[str], ref_date: Optional[date]) -> Optional[int]:
    dob = parse_iso_date(dob_str)
    if not dob or not ref_date:
        return None
    return ref_date.year - dob.year - ((ref_date.month, ref_date.day) < (dob.month, dob.day))


def detect_fraud_signals(
    *,
    claim_id: str,
    pages: List[Dict[str, Any]],
    extracted: Dict[str, Any],
    policy: Optional[Dict[str, Any]],
    other_claim_bills: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    flags: List[Dict[str, Any]] = []
    seen_codes: set[str] = set()

    def add_flag(code: str, title: str, explanation: str, evidence: List[str], severity: str = "high") -> None:
        if code in seen_codes:
            return
        seen_codes.add(code)
        flags.append(
            {
                "code": code,
                "severity": severity,
                "title": title,
                "explanation": explanation,
                "clause": "7.4",
                "evidence": evidence,
            }
        )

    fields = extracted.get("fields", {})
    ext = extracted.get("extended", {})
    observations = extracted.get("observations", [])

    # 1. total_mismatch: printed TOTAL vs computed line-item sum
    printed_total = ext.get("printed_total")
    computed_total = ext.get("computed_total") or 0.0
    line_items = extracted.get("line_items", [])
    if printed_total is not None and line_items and computed_total > 0:
        diff = abs(float(printed_total) - float(computed_total))
        tolerance = max(25.0, 0.005 * float(computed_total))
        if diff > tolerance:
            add_flag(
                "total_mismatch",
                "Bill total does not match its line items",
                f"Printed bill TOTAL is INR {printed_total:,.2f}, while sum of {len(line_items)} line items is INR {computed_total:,.2f} (difference INR {diff:,.2f}). Adjudication uses line-item sum.",
                [
                    f"Printed TOTAL: INR {printed_total:,.2f}",
                    f"Computed line-item sum: INR {computed_total:,.2f}",
                    f"Delta: INR {diff:,.2f}",
                ],
            )

    # 2. impossible_dates: discharge < admission, bill date < admission, or conflicting doc dates
    date_evidence: List[str] = []
    adm_dt = parse_iso_date(fields.get("admission_date"))
    dis_dt = parse_iso_date(fields.get("discharge_date"))
    if adm_dt and dis_dt and dis_dt < adm_dt:
        date_evidence.append(f"Discharge date {dis_dt} is before admission date {adm_dt}")

    bill_dt = parse_iso_date(ext.get("bill_date"))
    if bill_dt and adm_dt and bill_dt < adm_dt:
        date_evidence.append(f"Bill date {bill_dt} is before admission date {adm_dt}")

    # Check individual pages for inverted dates or cross-document conflicts
    adm_dates_seen = {}
    dis_dates_seen = {}
    for obs in observations:
        p_adm = parse_iso_date(obs.get("admission_date"))
        p_dis = parse_iso_date(obs.get("discharge_date"))
        if p_adm and p_dis and p_dis < p_adm:
            date_evidence.append(f"{obs['filename']}: discharge {p_dis} before admission {p_adm}")
        if p_adm:
            adm_dates_seen[obs["filename"]] = p_adm
        if p_dis:
            dis_dates_seen[obs["filename"]] = p_dis

    if len(set(adm_dates_seen.values())) > 1:
        date_evidence.append("Conflicting admission dates: " + ", ".join(f"{k}={v}" for k, v in adm_dates_seen.items()))
    if len(set(dis_dates_seen.values())) > 1:
        date_evidence.append("Conflicting discharge dates: " + ", ".join(f"{k}={v}" for k, v in dis_dates_seen.items()))

    if date_evidence:
        add_flag(
            "impossible_dates",
            "Discharge date before admission date on documents" if any("before" in e for e in date_evidence) else "Conflicting admission/discharge dates across documents",
            "Timeline anomaly detected across claim documents requiring officer verification.",
            date_evidence,
        )

    # 3. duplicate_bill: cross-claim match against existing bill pages
    bill_pages = [p for p in pages if p.get("page_type") == "bill"]
    dup_evidence: List[str] = []
    for bp in bill_pages:
        b_no = (bp.get("bill_no") or "").strip().upper()
        b_sha = bp.get("sha256_hash") or ""
        b_phash = bp.get("phash") or ""
        b_total = bp.get("printed_total")
        for other in other_claim_bills:
            o_clm = other.get("claim_id")
            if o_clm == claim_id:
                continue
            o_no = (other.get("bill_no") or "").strip().upper()
            if b_no and o_no and b_no == o_no:
                dup_evidence.append(f"Bill No '{b_no}' already submitted in {o_clm} ({other.get('filename')})")
                continue
            if len(bp.get("ocr_text", "")) > 80 and b_sha and b_sha == other.get("sha256_hash"):
                dup_evidence.append(f"Identical bill text hash matches {o_clm} ({other.get('filename')})")
                continue
            if b_phash and other.get("phash"):
                dist = hamming_distance_hex(b_phash, other["phash"])
                if dist <= 4 and b_total and other.get("printed_total") and abs(float(b_total) - float(other["printed_total"])) < 1.0:
                    dup_evidence.append(f"Visual bill image match (dHash distance {dist}) with {o_clm} ({other.get('filename')})")
                    continue
    if dup_evidence:
        add_flag(
            "duplicate_bill",
            "Duplicate bill detected across claims",
            "This bill matches a previously submitted claim's invoice number, content hash, or visual layout.",
            dup_evidence[:5],
        )

    # 4. name_age_mismatch: inconsistent patient name or age across documents / SOAP policy
    mismatch_evidence: List[str] = []
    ref_name_raw = (policy.get("MemberName") if policy else None) or fields.get("patient_name")
    ref_name = _norm_name(ref_name_raw)
    ref_date = adm_dt or date(2026, 11, 1)
    ref_age: Optional[int] = None
    if policy:
        if policy.get("DateOfBirth"):
            ref_age = _age_from_dob(policy["DateOfBirth"], ref_date)
        elif policy.get("Age") not in (None, ""):
            try:
                ref_age = int(policy["Age"])
            except (ValueError, TypeError):
                pass
    if ref_age is None and ext.get("dob"):
        ref_age = _age_from_dob(ext["dob"], ref_date)

    # Compare every document observation (skip Hindi-script names for Latin fuzzy comparison)
    for obs in observations:
        p_name_raw = obs.get("patient_name")
        if p_name_raw and ref_name and not re.search(r"[\u0900-\u097F]", p_name_raw):
            p_name = _norm_name(p_name_raw)
            if p_name and _names_conflict(ref_name, p_name):
                mismatch_evidence.append(f"Name mismatch on {obs['filename']} ({obs['page_type']}): '{p_name_raw}' vs policy member '{ref_name_raw}'")
        p_age = obs.get("age")
        if p_age is not None and ref_age is not None and abs(int(p_age) - int(ref_age)) >= 3:
            mismatch_evidence.append(f"Age mismatch on {obs['filename']} ({obs['page_type']}): {p_age} yrs vs policy/DOB age {ref_age} yrs")

    if mismatch_evidence:
        add_flag(
            "name_age_mismatch",
            "Patient name or age mismatch across documents",
            "Identity details on submitted documents do not match the policy record or other pages in this claim.",
            mismatch_evidence[:6],
        )

    return flags
