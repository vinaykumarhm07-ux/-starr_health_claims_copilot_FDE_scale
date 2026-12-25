"""Structured extraction per document type with field-level source provenance (M2)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})\b")
AMOUNT_RE = re.compile(r"([\d,]+\.\d{2}|[\d,]{3,})")
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")


def _clean_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = raw.strip().replace("/", "-")
    # Handle OCR typos like 2026-11-2T -> skip, or 2026-10-04
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        return s
    m = re.match(r"^(\d{2})-(\d{2})-(\d{4})$", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return None


def _parse_amount(raw: str) -> Optional[float]:
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace(" ", "").strip()
    # Fix common OCR letter confusions inside numbers
    cleaned = cleaned.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1")
    cleaned = re.sub(r"[^0-9.]", "", cleaned)
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _find_field(text: str, patterns: List[str]) -> Tuple[Optional[str], Optional[str]]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            val = m.group(1).strip(" :;|-\t")
            snippet = m.group(0).strip()
            if val:
                return val, snippet
    return None, None


def _clean_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    s = re.sub(r"[^A-Za-z\s.]", " ", name)
    s = re.sub(r"\s+", " ", s).strip(" .")
    # Fix common OCR confusion: uppercase 'I' read as lowercase 'l' (e.g. "lyer" -> "Iyer")
    s = re.sub(r"\bl([aeiouy][a-z]+)\b", lambda m: "I" + m.group(1) if m.group(1).lower() in ("yer", "ndu", "sha", "qbal") else m.group(0), s)
    # Remove trailing field labels accidentally captured
    for stop in ("Age", "Sex", "DOB", "Policy", "Date", "IP No"):
        s = re.sub(rf"\b{stop}\b.*$", "", s, flags=re.IGNORECASE).strip()
    return s if len(s) >= 2 else None


def _clean_diagnosis(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    # Strip ICD-10 code in parens even if OCR mangles leading letter e.g. "(A90)", "($52.5)", "(18.9)"
    s = re.sub(r"\s*\([A-Za-z$£0-9][0-9A-Za-z.]{1,5}\)\s*[—\-–.]*\s*$", "", raw.strip())
    s = re.sub(r"\s+", " ", s).strip(" .,:;—–-")
    return s if s else None


def _parse_age_sex(raw: Optional[str]) -> Tuple[Optional[int], Optional[str]]:
    if not raw:
        return None, None
    # Handle OCR reading "35 / M" as "357M" or "35/M" or "52 years"
    m = re.search(r"(\d{1,3})\s*(?:/|7|\|)?\s*([MF])\b", raw, flags=re.IGNORECASE)
    if m:
        age = int(m.group(1))
        if age > 110 and len(m.group(1)) == 3 and m.group(1).endswith("7"):
            age = int(m.group(1)[:2])
        if 0 < age <= 115:
            return age, m.group(2).upper()
    m2 = re.search(r"\b(\d{1,3})\s*(?:years?|yrs?|y)?\b", raw, flags=re.IGNORECASE)
    if m2:
        age = int(m2.group(1))
        if 0 < age <= 115:
            return age, None
    return None, None


def extract_bill_fields(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"line_items": []}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        out["hospital_name"] = lines[0]

    gstin_m = GSTIN_RE.search(text)
    if gstin_m:
        out["gstin"] = gstin_m.group(0)

    val, _ = _find_field(text, [r"Bill\s*No\.?\s*[:\-]?\s*([A-Z0-9/\-]+)"])
    if val:
        out["bill_no"] = val

    val, _ = _find_field(text, [r"Bill\s*Date\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["bill_date"] = _clean_date(val)

    val, _ = _find_field(text, [r"Patient\s*[:\-]\s*([^\n]+)"])
    if val:
        out["patient_name"] = _clean_name(val)

    val, _ = _find_field(text, [r"Age\s*/?\s*Sex\s*[:\-]?\s*([^\n]+)"])
    if val:
        age, sex = _parse_age_sex(val)
        if age is not None:
            out["age"] = age
        if sex:
            out["sex"] = sex

    val, _ = _find_field(text, [r"Policy\s*No\.?\s*[:\-]?\s*([A-Z0-9\-]+)"])
    if val:
        out["policy_number"] = val

    val, _ = _find_field(text, [r"Admitted\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["admission_date"] = _clean_date(val)

    val, _ = _find_field(text, [r"Discharged\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["discharge_date"] = _clean_date(val)

    # Room info e.g. "Single room @ Rs 5,000/day x 6" or "ICU @ Rs 12,000/day x 3"
    val, _ = _find_field(text, [r"Room\s*[:\-]\s*([^\n]+)"])
    if val:
        room_info: Dict[str, Any] = {"description": val, "is_icu": "icu" in val.lower()}
        rm = re.search(r"Rs\.?\s*([\d,]+(?:\.\d+)?)\s*/\s*day(?:\s*[xX\*]\s*(\d+))?", val, flags=re.IGNORECASE)
        if rm:
            room_info["rate_per_day"] = _parse_amount(rm.group(1))
            if rm.group(2):
                room_info["days"] = int(rm.group(2))
        out["room_info"] = room_info

    # Parse line items between Particulars header and TOTAL line
    in_table = False
    line_items: List[Dict[str, Any]] = []
    printed_total: Optional[float] = None

    def _extract_tail_amount(raw_line: str) -> Tuple[str, Optional[float]]:
        # Collapse OCR spaces inside numbers/decimals: "600. 00" -> "600.00", "68, 100.00" -> "68,100.00"
        s = re.sub(r"(\d)\s*,\s*(\d)", r"\1,\2", raw_line)
        s = re.sub(r"(\d)\s*\.\s*(\d{2})\b", r"\1.\2", s)
        s = re.sub(r"(\d)\s+(\d{3}\.\d{2})\b", r"\1,\2", s)
        # Strip trailing punctuation noise
        s = re.sub(r"[\s.,;:|_~`'\"]+$", "", s)
        m = re.search(r"([\d,]{1,9}\.\d{2}|[\d,]{3,9})$", s)
        if not m:
            return raw_line, None
        amt_val = _parse_amount(m.group(1))
        desc_part = s[: m.start()].strip()
        # Strip leading/trailing OCR speckle noise (e.g. "_ -..Diagnostics" or "7 Consumables . ;")
        desc_part = re.sub(r"^[\s\d_.,;:|/\-~`'\"]+", "", desc_part)
        desc_part = re.sub(r"[\s_.,;:|/\-~`'\"]+$", "", desc_part)
        return desc_part, amt_val

    for ln in lines:
        low = re.sub(r"^[\s_.,;:|/\-]+", "", ln).lower()
        if "particular" in low or ("amount" in low and ("rs" in low or "inr" in low)):
            in_table = True
            continue
        if re.match(r"^(?:grand\s+)?total\b", low) or re.match(r"^net\s+payable\b", low):
            # Reject lines heavily corrupted by the horizontal table divider (e.g. "TOTAL s—<—sSCti...™S AG 308")
            noise_chars = len(re.findall(r"[—–™©®‘’“”<>~^]", ln))
            if noise_chars <= 1:
                _, amt = _extract_tail_amount(ln)
                if amt is not None and amt > 0:
                    printed_total = amt
            in_table = False
            continue
        if "authorised" in low or "authorized" in low or "signatory" in low:
            in_table = False
            continue
        if in_table:
            desc, amt = _extract_tail_amount(ln)
            if amt is not None and amt > 0 and len(desc) >= 3 and re.search(r"[A-Za-z]{3,}", desc):
                line_items.append({"description": desc, "amount": amt})

    # Fallback: if table header OCR missed, look for known bill keywords anywhere in line
    if not line_items:
        known_line = re.compile(
            r"(Room rent|ICU charges?|Nursing charges?|Doctor visit charges?|Surgeon fees?|"
            r"Anaesthetist fees?|Anesthetist fees?|OT charges?|Implants?|Pharmacy|Medicines?|"
            r"Diagnostics?|Consumables?|Diet charges(?: for attendant)?|Gloves|Admission kit|"
            r"Toiletries|Attendant charges?|Documentation charges?|Telephone charges?|Cosmetic charges?)",
            flags=re.IGNORECASE,
        )
        for ln in lines:
            km = known_line.search(ln)
            if km:
                _, amt = _extract_tail_amount(ln)
                if amt is not None and amt > 0:
                    line_items.append({"description": km.group(1).strip(), "amount": amt})
        if printed_total is None:
            for ln in lines:
                low = re.sub(r"^[\s_.,;:|/\-]+", "", ln).lower()
                if re.match(r"^total\b", low):
                    _, amt = _extract_tail_amount(ln)
                    if amt is not None and amt > 0:
                        printed_total = amt

    out["line_items"] = line_items
    out["computed_total"] = round(sum(li["amount"] for li in line_items), 2)
    out["printed_total"] = printed_total
    return out


def extract_discharge_fields(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    val, _ = _find_field(text, [r"(?:Patient\s*)?Name\s*[:\-]\s*([^\n]+)"])
    if val:
        out["patient_name"] = _clean_name(val)

    val, _ = _find_field(text, [r"Age\s*[:\-]\s*([^\n]+)"])
    if val:
        age, _ = _parse_age_sex(val)
        if age is not None:
            out["age"] = age

    val, _ = _find_field(text, [r"Sex\s*[:\-]\s*([MF])"])
    if val:
        out["sex"] = val.upper()

    val, _ = _find_field(text, [r"IP\s*No\.?\s*[:\-]?\s*([A-Z0-9\-]+)"])
    if val:
        out["ip_no"] = val

    val, _ = _find_field(text, [r"Date\s*of\s*admission\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["admission_date"] = _clean_date(val)

    val, _ = _find_field(text, [r"Date\s*of\s*discharge\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["discharge_date"] = _clean_date(val)

    val, _ = _find_field(text, [r"Diagnosis\s*[:\-]\s*([^\n]+)"])
    if val:
        out["diagnosis_raw"] = val
        out["diagnosis"] = _clean_diagnosis(val)

    val, _ = _find_field(text, [r"Procedure\s*[:\-]\s*([^\n]+)"])
    if val:
        out["procedure"] = val.strip()

    val, _ = _find_field(text, [r"Treating\s*doctor\s*[:\-]\s*([^\n]+)"])
    if val:
        out["treating_doctor"] = val.strip()

    out["is_daycare_text"] = bool(re.search(r"\bday[\s\-]?care\b", text, flags=re.IGNORECASE))
    return out


def extract_id_fields(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    val, _ = _find_field(text, [r"Member\s*[:\-]\s*([^\n]+)"])
    if val:
        out["patient_name"] = _clean_name(val)

    val, _ = _find_field(text, [r"Policy\s*No\.?\s*[:\-]?\s*([A-Z0-9\-]+)"])
    if val:
        out["policy_number"] = val

    val, _ = _find_field(text, [r"Plan\s*[:\-]\s*([^\n]+)"])
    if val:
        out["plan"] = val.strip()

    val, _ = _find_field(text, [r"DOB\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["dob"] = _clean_date(val)

    val, _ = _find_field(text, [r"Sum\s*insured\s*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+)"])
    if val:
        amt = _parse_amount(val)
        if amt:
            out["sum_insured"] = int(amt)
    return out


def extract_prescription_fields(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    val, _ = _find_field(text, [r"(?:Name|Patient|रोगी(?:\s*का\s*नाम)?)\s*[:\-]\s*([^\n]+)"])
    if val:
        out["patient_name"] = _clean_name(val) if not re.search(r"[\u0900-\u097F]", val) else val.strip()
    val, _ = _find_field(text, [r"(?:Date|दिनांक|तिथि)\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["date"] = _clean_date(val)
    meds = [ln.strip() for ln in text.splitlines() if re.search(r"\b(?:Rx|Tab|Cap|Syp|Inj)\b|गोली|दवा", ln, flags=re.IGNORECASE)]
    if meds:
        out["medications"] = meds
    return out


def extract_lab_fields(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    val, _ = _find_field(text, [r"Patient\s*[:\-]\s*([^\n]+)"])
    if val:
        out["patient_name"] = _clean_name(val)
    val, _ = _find_field(text, [r"Collected\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})"])
    if val:
        out["collected_date"] = _clean_date(val)
    return out


def extract_all_pages_and_consolidate(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Run type-specific extraction on each page and consolidate canonical claim fields + provenance."""
    provenance: Dict[str, Dict[str, Any]] = {}
    per_doc_observations: List[Dict[str, Any]] = []

    best_bill_page: Optional[Dict[str, Any]] = None
    best_discharge_page: Optional[Dict[str, Any]] = None
    best_id_page: Optional[Dict[str, Any]] = None

    for p in pages:
        ptype = p["page_type"]
        text = p.get("ocr_text", "")
        if ptype == "bill":
            ef = extract_bill_fields(text)
            p["bill_no"] = ef.get("bill_no")
            p["gstin"] = ef.get("gstin")
            p["printed_total"] = ef.get("printed_total")
            if best_bill_page is None or len(ef.get("line_items", [])) > len(best_bill_page.get("extracted_fields", {}).get("line_items", [])):
                best_bill_page = p
        elif ptype == "discharge":
            ef = extract_discharge_fields(text)
            if best_discharge_page is None or len(ef) > len(best_discharge_page.get("extracted_fields", {})):
                best_discharge_page = p
        elif ptype == "id":
            ef = extract_id_fields(text)
            if best_id_page is None or len(ef) > len(best_id_page.get("extracted_fields", {})):
                best_id_page = p
        elif ptype == "prescription":
            ef = extract_prescription_fields(text)
        elif ptype == "lab":
            ef = extract_lab_fields(text)
        else:
            ef = {}

        p["extracted_fields"] = ef
        per_doc_observations.append(
            {
                "page_id": p["page_id"],
                "filename": p["filename"],
                "page_type": ptype,
                "patient_name": ef.get("patient_name"),
                "age": ef.get("age"),
                "dob": ef.get("dob"),
                "admission_date": ef.get("admission_date"),
                "discharge_date": ef.get("discharge_date"),
                "bill_date": ef.get("bill_date"),
            }
        )

    def pick_field(field_name: str, priority_pages: List[Optional[Dict[str, Any]]], fallback_key: Optional[str] = None) -> Any:
        key = fallback_key or field_name
        for pg in priority_pages:
            if not pg:
                continue
            val = pg.get("extracted_fields", {}).get(key)
            if val not in (None, "", []):
                provenance[field_name] = {
                    "value": val,
                    "page_id": pg["page_id"],
                    "filename": pg["filename"],
                    "page_number": pg["page_number"],
                    "page_type": pg["page_type"],
                    "confidence": pg.get("ocr_confidence", 0.0),
                    "snippet": f"{key}: {val}",
                }
                return val
        return None

    other_pages = [p for p in pages if p not in (best_bill_page, best_discharge_page, best_id_page)]
    patient_name = pick_field("patient_name", [best_discharge_page, best_bill_page, best_id_page] + other_pages)
    admission_date = pick_field("admission_date", [best_discharge_page, best_bill_page] + other_pages)
    discharge_date = pick_field("discharge_date", [best_discharge_page, best_bill_page] + other_pages)
    diagnosis = pick_field("diagnosis", [best_discharge_page] + other_pages)
    procedure = pick_field("procedure", [best_discharge_page])
    policy_number = pick_field("policy_number", [best_id_page, best_bill_page])
    extracted_age = pick_field("age", [best_discharge_page, best_bill_page])
    dob = pick_field("dob", [best_id_page])

    line_items = best_bill_page["extracted_fields"].get("line_items", []) if best_bill_page else []
    computed_total = round(sum(float(li.get("amount") or 0) for li in line_items), 2)
    printed_total = best_bill_page["extracted_fields"].get("printed_total") if best_bill_page else None
    total_billed = int(round(computed_total)) if computed_total > 0 else (int(round(printed_total)) if printed_total else 0)

    if best_bill_page:
        provenance["total_billed"] = {
            "value": total_billed,
            "page_id": best_bill_page["page_id"],
            "filename": best_bill_page["filename"],
            "page_number": best_bill_page["page_number"],
            "page_type": "bill",
            "confidence": best_bill_page.get("ocr_confidence", 0.0),
            "snippet": f"Line sum: INR {computed_total:,.2f}" + (f" (Printed TOTAL: INR {printed_total:,.2f})" if printed_total else ""),
        }

    room_info = best_bill_page["extracted_fields"].get("room_info", {}) if best_bill_page else {}
    discharge_text = best_discharge_page.get("ocr_text", "") if best_discharge_page else ""
    hospital_name = best_bill_page["extracted_fields"].get("hospital_name") if best_bill_page else None

    return {
        "fields": {
            "patient_name": patient_name,
            "admission_date": admission_date,
            "discharge_date": discharge_date,
            "diagnosis": diagnosis,
            "total_billed": total_billed,
        },
        "extended": {
            "procedure": procedure,
            "policy_number": policy_number,
            "age": extracted_age,
            "dob": dob,
            "hospital_name": hospital_name,
            "bill_no": best_bill_page["extracted_fields"].get("bill_no") if best_bill_page else None,
            "bill_date": best_bill_page["extracted_fields"].get("bill_date") if best_bill_page else None,
            "gstin": best_bill_page["extracted_fields"].get("gstin") if best_bill_page else None,
            "printed_total": printed_total,
            "computed_total": computed_total,
            "plan_from_id": best_id_page["extracted_fields"].get("plan") if best_id_page else None,
            "sum_insured_from_id": best_id_page["extracted_fields"].get("sum_insured") if best_id_page else None,
            "is_daycare_text": bool(best_discharge_page and best_discharge_page["extracted_fields"].get("is_daycare_text")),
        },
        "line_items": line_items,
        "room_info": room_info,
        "discharge_text": discharge_text,
        "provenance": provenance,
        "observations": per_doc_observations,
        "primary_bill_page_id": best_bill_page["page_id"] if best_bill_page else None,
        "primary_discharge_page_id": best_discharge_page["page_id"] if best_discharge_page else None,
        "primary_id_page_id": best_id_page["page_id"] if best_id_page else None,
    }
