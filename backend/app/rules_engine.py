"""Deterministic, date-versioned adjudication rules engine (M3 + M7).

All financial math, waiting-period checks, room-rent capping, proportionate deductions,
sub-limits, day-care overrides, and co-pay caps live here—NEVER in an LLM prompt.

Rule versions (selected strictly by claim admission_date):
  - v2026.1: admission_date <  2027-01-01 (pre-M7 policy year rules)
  - v2027.1: admission_date >= 2027-01-01 (M7 policy year: day-care room-rent waiver
             + 15% non-network hospital co-pay capped at 30% total)
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from .config import ENABLE_V2027_RULES, RULES_V2027_EFFECTIVE_DATE
from .policy_catalog import POLICY_SPECS, get_clause_quote, normalize_plan_key

# Clause 5.1 non-payable line-item keywords
NON_PAYABLE_KEYWORDS = (
    "admission kit",
    "toiletries",
    "toiletry",
    "attendant charge",
    "attendant fee",
    "attendant diet",
    "diet charges for attendant",
    "diet for attendant",
    "documentation charge",
    "documentation fee",
    "gloves",
    "glove",
    "telephone charge",
    "telephone",
    "cosmetic charge",
    "cosmetic",
    "registration charge",
    "registration fee",
)

# Clause 4.2 proportionate-deduction-eligible line categories
PROP_ELIGIBLE_CATEGORIES = {
    "room_rent",
    "nursing",
    "doctor_visit",
    "surgeon_fee",
    "anaesthetist_fee",
    "ot_charges",
}

# Clause 5.2 outright excluded conditions
EXCLUSION_KEYWORDS = (
    "cosmetic treatment",
    "cosmetic surgery",
    "rhinoplasty",
    "liposuction",
    "botox",
    "self-inflicted",
    "self inflicted",
    "suicide",
    "outside india",
    "abroad treatment",
)

# Clause 3.1 accident exemption from 30-day initial waiting period
ACCIDENT_KEYWORDS = (
    "accident",
    "fracture",
    "trauma",
    "rta",
    "road traffic",
    "fall",
    "burn",
    "injury",
    "dislocation",
)

# Clause 3.2 24-month specific waiting period diagnoses
SPECIFIC_WAITING_KEYWORDS = (
    "cataract",
    "inguinal hernia",
    "hernia",
    "knee replacement",
    "hysterectomy",
    "kidney stone",
    "renal calcul",
    "lithotripsy",
    "nephrolithiasis",
)

# M7 Day-care procedure list
DAYCARE_PROCEDURE_KEYWORDS = (
    "cataract",
    "phacoemulsification",
    "dialysis",
    "hemodialysis",
    "chemotherapy",
    "chemo",
    "lithotripsy",
    "kidney stone",
    "eswl",
    "tonsillectomy",
    "endoscop",
    "colonoscop",
    "bronchoscop",
    "laparoscop",
)

# Threshold for approve vs partial when payable >= 95% of billed (non-payable consumables only)
APPROVE_RATIO_THRESHOLD = 0.95


def parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    s = str(value).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def select_rules_version(admission_date: Optional[str], force_version: Optional[str] = None) -> str:
    """Route strictly by admission date unless explicitly pinned for eval comparison."""
    if force_version in ("v2026.1", "v2027.1"):
        return force_version
    if not ENABLE_V2027_RULES:
        return "v2026.1"
    adm = parse_iso_date(admission_date)
    cutoff = parse_iso_date(RULES_V2027_EFFECTIVE_DATE) or date(2027, 1, 1)
    if adm and adm >= cutoff:
        return "v2027.1"
    return "v2026.1"


def classify_line_item(description: str) -> Tuple[str, bool]:
    """Return (category, is_non_payable)."""
    low = (description or "").strip().lower()
    for kw in NON_PAYABLE_KEYWORDS:
        if kw in low:
            return ("non_payable", True)
    if "icu" in low and ("room" in low or "rent" in low or "bed" in low or "charge" in low):
        return ("room_rent", False)
    if "room" in low and ("rent" in low or "charge" in low or "ward" in low):
        return ("room_rent", False)
    if "nursing" in low or "nurse" in low:
        return ("nursing", False)
    if "doctor" in low or "visit" in low or "consultant" in low or "physician" in low:
        return ("doctor_visit", False)
    if "surgeon" in low or "surgery fee" in low or "surgical fee" in low:
        return ("surgeon_fee", False)
    if "anaesth" in low or "anesth" in low:
        return ("anaesthetist_fee", False)
    if re.search(r"\bot\b|operation theat", low):
        return ("ot_charges", False)
    if "implant" in low or "iol" in low or "lens" in low or "stent" in low:
        return ("implant", False)
    if "pharmac" in low or "medicine" in low or "drug" in low:
        return ("pharmacy", False)
    if "diagnost" in low or "lab" in low or "investigation" in low or "patholog" in low or "radiolog" in low or "scan" in low:
        return ("diagnostics", False)
    if "consumable" in low or "syringe" in low or "disposable" in low:
        return ("consumables", False)
    if "diet" in low and "attendant" in low:
        return ("non_payable", True)
    return ("other", False)


def detect_claim_type(
    admission_date: Optional[str],
    discharge_date: Optional[str],
    discharge_text: str = "",
    diagnosis: str = "",
    procedure: str = "",
) -> Tuple[str, str]:
    """Return ('daycare' | 'inpatient', reason)."""
    combined_dc = (discharge_text or "").lower()
    if re.search(r"\bday[\s\-]?care\b", combined_dc):
        return ("daycare", "Discharge summary explicitly specifies day-care treatment")

    adm = parse_iso_date(admission_date)
    dis = parse_iso_date(discharge_date)
    if adm and dis and adm == dis:
        return ("daycare", "Same-day admission and discharge (under 24 hours)")

    # Secondary check: explicit daycare phrase in procedure/diagnosis
    proc_diag = f"{diagnosis} {procedure}".lower()
    if re.search(r"\bday[\s\-]?care\b", proc_diag):
        return ("daycare", "Procedure/diagnosis marked as day-care")

    return ("inpatient", "Inpatient admission (>= 24 hours)")


def _compute_months_between(start: date, end: date) -> float:
    return (end.year - start.year) * 12 + (end.month - start.month) + (end.day - start.day) / 30.4375


def _compute_age_at_admission(policy: Dict[str, Any], admission_date: Optional[date], extracted_age: Optional[int]) -> Optional[int]:
    dob = parse_iso_date(policy.get("DateOfBirth"))
    if dob and admission_date:
        years = admission_date.year - dob.year - ((admission_date.month, admission_date.day) < (dob.month, dob.day))
        return max(0, years)
    if policy.get("Age") not in (None, ""):
        try:
            return int(policy["Age"])
        except (ValueError, TypeError):
            pass
    return extracted_age


def _format_inr(amount: float | int) -> str:
    val = int(round(amount))
    s = str(abs(val))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        s = ",".join(reversed(groups)) + "," + last3
    return f"INR {s}" if val >= 0 else f"-INR {s}"


def adjudicate_claim(
    *,
    line_items: List[Dict[str, Any]],
    policy: Dict[str, Any],
    admission_date: Optional[str],
    discharge_date: Optional[str],
    diagnosis: str = "",
    procedure: str = "",
    discharge_text: str = "",
    room_info: Optional[Dict[str, Any]] = None,
    fraud_flags: Optional[List[Dict[str, Any]]] = None,
    network: Optional[bool] = None,
    extracted_age: Optional[int] = None,
    force_rules_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Run deterministic policy adjudication and return complete audit-ready breakdown."""
    fraud_flags = fraud_flags or []
    room_info = room_info or {}
    rules_version = select_rules_version(admission_date, force_version=force_rules_version)
    is_v2027 = rules_version == "v2027.1"

    plan_key = normalize_plan_key(policy.get("Plan"))
    spec = POLICY_SPECS[plan_key]
    sum_insured = float(policy.get("SumInsured") or 500000)
    adm_dt = parse_iso_date(admission_date)
    dis_dt = parse_iso_date(discharge_date)
    first_start_dt = parse_iso_date(policy.get("FirstPolicyStartDate"))
    age_at_admission = _compute_age_at_admission(policy, adm_dt, extracted_age)

    # Determine claim type (M7: day-care detection)
    claim_type, claim_type_reason = detect_claim_type(
        admission_date=admission_date,
        discharge_date=discharge_date,
        discharge_text=discharge_text,
        diagnosis=diagnosis,
        procedure=procedure,
    )
    daycare_waiver_applied = bool(is_v2027 and claim_type == "daycare")

    # Compute total billed from line items (ground truth per clause 7.4)
    total_billed = round(sum(float(li.get("amount") or 0) for li in line_items), 2)

    clauses_cited: List[str] = []
    reasons: List[str] = []
    steps: List[Dict[str, Any]] = []

    def cite(c: str) -> None:
        if c not in clauses_cited:
            clauses_cited.append(c)

    # Step 1: Check outright exclusions (Clause 5.2)
    diag_proc_low = f"{diagnosis} {procedure}".lower()
    excluded_hit = next((kw for kw in EXCLUSION_KEYWORDS if kw in diag_proc_low), None)
    if excluded_hit:
        cite("5.2")
        line_results = [
            {
                "description": li.get("description", ""),
                "category": "excluded",
                "billed_amount": float(li.get("amount") or 0),
                "non_payable_deduction": float(li.get("amount") or 0),
                "proportionate_deduction": 0.0,
                "ratio": 0.0,
                "payable_amount": 0.0,
                "clause": "5.2",
                "reason": f"Excluded condition/treatment ({excluded_hit}) under clause 5.2",
            }
            for li in line_items
        ]
        return _finalize_result(
            decision="reject",
            payable_amount=0,
            total_billed=total_billed,
            rules_version=rules_version,
            plan_key=plan_key,
            policy=policy,
            claim_type=claim_type,
            claim_type_reason=claim_type_reason,
            daycare_waiver_applied=daycare_waiver_applied,
            network=network,
            age_at_admission=age_at_admission,
            room_limit_per_day=None,
            actual_room_per_day=None,
            room_ratio=1.0,
            is_icu=False,
            non_payable_total=total_billed,
            prop_deduction_total=0.0,
            sublimit_deduction=0.0,
            age_copay_rate=0.0,
            non_network_copay_rate=0.0,
            effective_copay_rate=0.0,
            copay_capped=False,
            copay_amount=0.0,
            clauses_cited=clauses_cited,
            reasons=[f"Excluded under clause 5.2 ({excluded_hit})"],
            line_results=line_results,
            steps=[{"step": "Exclusion check", "clause": "5.2", "impact": -total_billed, "detail": f"Matched excluded keyword: {excluded_hit}"}],
            fraud_flags=fraud_flags,
        )

    # Step 2: Waiting periods (Clause 3.1 & 3.2)
    is_accident = any(kw in diag_proc_low for kw in ACCIDENT_KEYWORDS)
    if first_start_dt and adm_dt and adm_dt >= first_start_dt:
        days_since_start = (adm_dt - first_start_dt).days
        months_since_start = _compute_months_between(first_start_dt, adm_dt)
        if days_since_start < 30 and not is_accident:
            cite("3.1")
            msg = f"Initial 30-day waiting period not completed ({days_since_start} days since policy start {first_start_dt})"
            return _build_waiting_reject(msg, "3.1", line_items, total_billed, rules_version, plan_key, policy, claim_type, claim_type_reason, daycare_waiver_applied, network, age_at_admission, fraud_flags)
        specific_hit = next((kw for kw in SPECIFIC_WAITING_KEYWORDS if kw in diag_proc_low), None)
        if specific_hit and months_since_start < 24.0:
            cite("3.2")
            msg = f"24-month specific waiting period for {specific_hit} not completed ({months_since_start:.1f} months since {first_start_dt})"
            return _build_waiting_reject(msg, "3.2", line_items, total_billed, rules_version, plan_key, policy, claim_type, claim_type_reason, daycare_waiver_applied, network, age_at_admission, fraud_flags)

    # Step 3: Determine room-rent limit (4.1) & proportionate ratio (4.2)
    room_desc = str(room_info.get("description") or "")
    is_icu = bool(room_info.get("is_icu")) or ("icu" in room_desc.lower())
    if spec["room_rent_mode"] == "percent_si":
        room_limit_per_day = sum_insured * (spec["icu_room_pct"] if is_icu else spec["normal_room_pct"])
    else:
        room_limit_per_day = float(spec["icu_room_fixed"] if is_icu else spec["normal_room_fixed"])

    actual_room_per_day: Optional[float] = None
    if room_info.get("rate_per_day"):
        try:
            actual_room_per_day = float(room_info["rate_per_day"])
        except (ValueError, TypeError):
            actual_room_per_day = None
    elif adm_dt and dis_dt and dis_dt > adm_dt:
        stay_days = max(1, (dis_dt - adm_dt).days)
        room_sum = sum(float(li.get("amount") or 0) for li in line_items if classify_line_item(li.get("description", ""))[0] == "room_rent")
        if room_sum > 0:
            actual_room_per_day = round(room_sum / stay_days, 2)

    if daycare_waiver_applied:
        cite("1.1-DC")
        room_ratio = 1.0
        steps.append({
            "step": "Day-care waiver (v2027.1)",
            "clause": "1.1-DC",
            "impact": 0.0,
            "detail": f"Day-care claim ({claim_type_reason}): room-rent cap (4.1) and proportionate deduction (4.2) waived.",
        })
    elif actual_room_per_day and actual_room_per_day > room_limit_per_day:
        room_ratio = room_limit_per_day / actual_room_per_day
        cite("4.1")
        cite("4.2")
        steps.append({
            "step": "Room-rent limit & ratio",
            "clause": "4.1 / 4.2",
            "impact": 0.0,
            "detail": f"Charged {_format_inr(actual_room_per_day)}/day vs limit {_format_inr(room_limit_per_day)}/day ({'ICU' if is_icu else 'Normal'}). Proportionate factor = {room_ratio:.4f}.",
        })
    else:
        room_ratio = 1.0

    # Step 4: Per-line deductions (5.1 non-payables + 4.2 proportionate)
    line_results: List[Dict[str, Any]] = []
    non_payable_total = 0.0
    prop_deduction_total = 0.0
    subtotal_after_lines = 0.0
    has_non_payable = False

    for li in line_items:
        desc = str(li.get("description") or "").strip()
        amt = float(li.get("amount") or 0)
        cat, is_np = classify_line_item(desc)
        if is_np:
            has_non_payable = True
            non_payable_total += amt
            line_results.append({
                "description": desc,
                "category": cat,
                "billed_amount": round(amt, 2),
                "non_payable_deduction": round(amt, 2),
                "proportionate_deduction": 0.0,
                "ratio": 0.0,
                "payable_amount": 0.0,
                "clause": "5.1",
                "reason": "Non-payable item excluded under clause 5.1",
            })
        elif room_ratio < 1.0 and cat in PROP_ELIGIBLE_CATEGORIES:
            pay = amt * room_ratio
            ded = amt - pay
            prop_deduction_total += ded
            subtotal_after_lines += pay
            line_results.append({
                "description": desc,
                "category": cat,
                "billed_amount": round(amt, 2),
                "non_payable_deduction": 0.0,
                "proportionate_deduction": round(ded, 2),
                "ratio": round(room_ratio, 4),
                "payable_amount": round(pay, 2),
                "clause": "4.2",
                "reason": f"Proportionate deduction ({room_ratio*100:.1f}% = {_format_inr(room_limit_per_day)}/{_format_inr(actual_room_per_day or 0)}) per clause 4.2",
            })
        else:
            subtotal_after_lines += amt
            reason = (
                "Day-care claim: room-rent cap waived (v2027.1)"
                if (daycare_waiver_applied and cat in PROP_ELIGIBLE_CATEGORIES)
                else ("Not subject to proportionate reduction (clause 4.2)" if room_ratio < 1.0 else "Payable as per policy (clause 2.1)")
            )
            line_results.append({
                "description": desc,
                "category": cat,
                "billed_amount": round(amt, 2),
                "non_payable_deduction": 0.0,
                "proportionate_deduction": 0.0,
                "ratio": 1.0,
                "payable_amount": round(amt, 2),
                "clause": "1.1-DC" if (daycare_waiver_applied and cat in PROP_ELIGIBLE_CATEGORIES) else "2.1",
                "reason": reason,
            })

    if has_non_payable:
        cite("5.1")
        steps.append({
            "step": "Non-payable items",
            "clause": "5.1",
            "impact": -round(non_payable_total, 2),
            "detail": f"Deducted {_format_inr(non_payable_total)} across non-payable items.",
        })
    if prop_deduction_total > 0:
        steps.append({
            "step": "Proportionate deduction",
            "clause": "4.2",
            "impact": -round(prop_deduction_total, 2),
            "detail": f"Applied room-rent ratio {room_ratio:.4f} to room, nursing, doctor, surgeon, anaesthetist, and OT charges.",
        })

    running = subtotal_after_lines

    # Step 5: Cataract sub-limit (Clause 4.3) — applied after other deductions, before co-pay
    sublimit_deduction = 0.0
    is_cataract = "cataract" in diag_proc_low or "phacoemulsification" in diag_proc_low
    if is_cataract:
        cat_limit = float(spec["cataract_sublimit"])
        if running > cat_limit:
            sublimit_deduction = running - cat_limit
            running = cat_limit
            cite("4.3")
            reasons.append(f"Cataract sub-limit {_format_inr(cat_limit)} (clause 4.3)")
            steps.append({
                "step": "Cataract sub-limit",
                "clause": "4.3",
                "impact": -round(sublimit_deduction, 2),
                "detail": f"Capped admissible amount to {_format_inr(cat_limit)} per eye under clause 4.3.",
            })

    # Step 6: Sum insured cap (Clause 1.3)
    if running > sum_insured:
        si_ded = running - sum_insured
        running = sum_insured
        cite("1.3")
        reasons.append(f"Capped at sum insured {_format_inr(sum_insured)} (clause 1.3)")
        steps.append({
            "step": "Sum insured cap",
            "clause": "1.3",
            "impact": -round(si_ded, 2),
            "detail": f"Capped at policy sum insured {_format_inr(sum_insured)}.",
        })

    # Step 7: Co-pay (Clause 6.1 age co-pay + v2027.1 Clause 6.2 non-network co-pay, capped at 30%)
    age_copay_rate = 0.0
    if spec["age_copay_rate"] > 0:
        if plan_key == "senior" or (age_at_admission is not None and age_at_admission >= spec["age_copay_min_age"]):
            age_copay_rate = spec["age_copay_rate"]

    non_network_copay_rate = 0.0
    if is_v2027 and network is False:
        non_network_copay_rate = 0.15

    raw_copay_rate = age_copay_rate + non_network_copay_rate
    copay_capped = raw_copay_rate > 0.30
    effective_copay_rate = min(0.30, raw_copay_rate)
    copay_amount = 0.0

    if effective_copay_rate > 0:
        copay_amount = running * effective_copay_rate
        running = running - copay_amount
        if age_copay_rate > 0:
            cite("6.1")
            reasons.append(f"Co-pay {int(round(age_copay_rate*100))}% (clause 6.1)")
        if non_network_copay_rate > 0:
            cite("6.2")
            if copay_capped:
                reasons.append("Non-network co-pay 15% (clause 6.2); total co-pay capped at 30%")
            else:
                reasons.append("Non-network hospital co-pay 15% (clause 6.2)")
        steps.append({
            "step": "Co-payment",
            "clause": "6.1 / 6.2" if (age_copay_rate > 0 and non_network_copay_rate > 0) else ("6.2" if non_network_copay_rate > 0 else "6.1"),
            "impact": -round(copay_amount, 2),
            "detail": (
                f"Age co-pay {int(age_copay_rate*100)}% + Non-network co-pay {int(non_network_copay_rate*100)}% = "
                f"{int(round(raw_copay_rate*100))}% → effective {int(round(effective_copay_rate*100))}%"
                + (" (capped at 30%)" if copay_capped else "")
            ),
        })

    payable_amount = max(0, int(round(running)))

    # Step 8: Decision classification
    high_fraud_reasons = [f.get("title") or f.get("code") for f in fraud_flags if f.get("severity", "high") != "info"]
    if high_fraud_reasons:
        decision = "query"
        cite("7.4")
        fraud_prefix = "; ".join(f"{r} (clause 7.4)" for r in high_fraud_reasons)
        reasons = [fraud_prefix] + reasons
    elif payable_amount == 0:
        decision = "reject"
    elif total_billed > 0 and payable_amount >= total_billed * APPROVE_RATIO_THRESHOLD:
        decision = "approve"
    else:
        decision = "partial"

    if not reasons:
        reasons.append("Payable as per policy")

    if is_v2027 and claim_type == "daycare":
        reasons.append("Claim type: day-care (room-rent cap & proportionate deduction waived under v2027.1)")
    else:
        reasons.append(f"Claim type: {claim_type} (rules {rules_version})")

    return _finalize_result(
        decision=decision,
        payable_amount=payable_amount,
        total_billed=total_billed,
        rules_version=rules_version,
        plan_key=plan_key,
        policy=policy,
        claim_type=claim_type,
        claim_type_reason=claim_type_reason,
        daycare_waiver_applied=daycare_waiver_applied,
        network=network,
        age_at_admission=age_at_admission,
        room_limit_per_day=room_limit_per_day,
        actual_room_per_day=actual_room_per_day,
        room_ratio=room_ratio,
        is_icu=is_icu,
        non_payable_total=non_payable_total,
        prop_deduction_total=prop_deduction_total,
        sublimit_deduction=sublimit_deduction,
        age_copay_rate=age_copay_rate,
        non_network_copay_rate=non_network_copay_rate,
        effective_copay_rate=effective_copay_rate,
        copay_capped=copay_capped,
        copay_amount=copay_amount,
        clauses_cited=sorted(clauses_cited),
        reasons=reasons,
        line_results=line_results,
        steps=steps,
        fraud_flags=fraud_flags,
    )


def _build_waiting_reject(
    msg: str,
    clause: str,
    line_items: List[Dict[str, Any]],
    total_billed: float,
    rules_version: str,
    plan_key: str,
    policy: Dict[str, Any],
    claim_type: str,
    claim_type_reason: str,
    daycare_waiver_applied: bool,
    network: Optional[bool],
    age_at_admission: Optional[int],
    fraud_flags: List[Dict[str, Any]],
) -> Dict[str, Any]:
    line_results = [
        {
            "description": li.get("description", ""),
            "category": "waiting_period",
            "billed_amount": float(li.get("amount") or 0),
            "non_payable_deduction": float(li.get("amount") or 0),
            "proportionate_deduction": 0.0,
            "ratio": 0.0,
            "payable_amount": 0.0,
            "clause": clause,
            "reason": msg,
        }
        for li in line_items
    ]
    return _finalize_result(
        decision="reject",
        payable_amount=0,
        total_billed=total_billed,
        rules_version=rules_version,
        plan_key=plan_key,
        policy=policy,
        claim_type=claim_type,
        claim_type_reason=claim_type_reason,
        daycare_waiver_applied=daycare_waiver_applied,
        network=network,
        age_at_admission=age_at_admission,
        room_limit_per_day=None,
        actual_room_per_day=None,
        room_ratio=1.0,
        is_icu=False,
        non_payable_total=total_billed,
        prop_deduction_total=0.0,
        sublimit_deduction=0.0,
        age_copay_rate=0.0,
        non_network_copay_rate=0.0,
        effective_copay_rate=0.0,
        copay_capped=False,
        copay_amount=0.0,
        clauses_cited=[clause],
        reasons=[msg, f"Claim type: {claim_type} (rules {rules_version})"],
        line_results=line_results,
        steps=[{"step": "Waiting period check", "clause": clause, "impact": -total_billed, "detail": msg}],
        fraud_flags=fraud_flags,
    )


def _finalize_result(**kwargs: Any) -> Dict[str, Any]:
    plan_key = kwargs["plan_key"]
    citations_detail = [
        {"clause": c, "text": get_clause_quote(plan_key, c)}
        for c in kwargs["clauses_cited"]
    ]
    return {
        "decision": kwargs["decision"],
        "payable_amount": int(kwargs["payable_amount"]),
        "total_billed": int(round(kwargs["total_billed"])),
        "rules_version": kwargs["rules_version"],
        "plan_key": plan_key,
        "plan_name": POLICY_SPECS[plan_key]["display_name"],
        "policy_number": kwargs["policy"].get("PolicyNumber", ""),
        "sum_insured": int(float(kwargs["policy"].get("SumInsured") or 0)),
        "claim_type": kwargs["claim_type"],
        "claim_type_reason": kwargs["claim_type_reason"],
        "daycare_waiver_applied": kwargs["daycare_waiver_applied"],
        "network": kwargs["network"],
        "age_at_admission": kwargs["age_at_admission"],
        "room_rent": {
            "limit_per_day": round(kwargs["room_limit_per_day"], 2) if kwargs["room_limit_per_day"] is not None else None,
            "actual_per_day": round(kwargs["actual_room_per_day"], 2) if kwargs["actual_room_per_day"] is not None else None,
            "ratio": round(kwargs["room_ratio"], 4),
            "is_icu": kwargs["is_icu"],
            "waived": kwargs["daycare_waiver_applied"],
        },
        "deductions": {
            "non_payable_total": round(kwargs["non_payable_total"], 2),
            "proportionate_total": round(kwargs["prop_deduction_total"], 2),
            "sublimit_deduction": round(kwargs["sublimit_deduction"], 2),
            "copay_amount": round(kwargs["copay_amount"], 2),
        },
        "copay": {
            "age_rate": round(kwargs["age_copay_rate"], 4),
            "non_network_rate": round(kwargs["non_network_copay_rate"], 4),
            "effective_rate": round(kwargs["effective_copay_rate"], 4),
            "capped_at_30": kwargs["copay_capped"],
            "amount": round(kwargs["copay_amount"], 2),
        },
        "policy_clauses": kwargs["clauses_cited"],
        "citations": citations_detail,
        "reason": "; ".join(kwargs["reasons"]),
        "reasons_list": kwargs["reasons"],
        "line_results": kwargs["line_results"],
        "steps": kwargs["steps"],
    }
