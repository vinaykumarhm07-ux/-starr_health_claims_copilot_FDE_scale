"""Structured policy wording catalog for Starr Smart Health, Family Floater, and Senior Care.

Includes exact clause text from the 3 policy PDFs plus the M7 Policy Year 2027 addendum
(effective for admissions on or after 2027-01-01).
"""

from __future__ import annotations

from typing import Dict, Any

PLAN_KEY_ALIASES = {
    "starr smart health": "smart",
    "smart health": "smart",
    "smart": "smart",
    "starr family floater": "family",
    "family floater": "family",
    "family": "family",
    "starr senior care": "senior",
    "senior care": "senior",
    "senior": "senior",
}


def normalize_plan_key(plan_name: str | None) -> str:
    if not plan_name:
        return "smart"
    low = plan_name.strip().lower()
    for alias, key in PLAN_KEY_ALIASES.items():
        if alias in low:
            return key
    return "smart"


POLICY_SPECS: Dict[str, Dict[str, Any]] = {
    "smart": {
        "display_name": "Starr Smart Health",
        "uin": "STHHLIP26001V05",
        "room_rent_mode": "percent_si",
        "normal_room_pct": 0.01,
        "icu_room_pct": 0.02,
        "cataract_sublimit": 40000,
        "age_copay_rate": 0.10,
        "age_copay_min_age": 61,
        "clauses": {
            "1.1": "Hospitalisation means admission for at least 24 consecutive hours, except day care procedures listed in Annexure II.",
            "1.2": "Network hospital means a hospital empanelled with Starr Health.",
            "1.3": "Sum insured is the maximum amount payable in a policy year.",
            "2.1": "In-patient treatment: room rent, nursing, doctor and surgeon fees, OT charges, medicines, implants, consumables and diagnostics incurred during hospitalisation, subject to the limits in Section 4.",
            "3.1": "Initial waiting period. Expenses for any illness contracted within 30 days of the first policy start date are not payable. This does not apply to accidents.",
            "3.2": "Specific waiting period. Treatment of cataract, inguinal hernia, knee replacement, hysterectomy and kidney stones is payable only after 24 months of continuous coverage from the first policy start date.",
            "4.1": "Room rent limit. Room rent is payable up to 1% of the sum insured per day for a normal room and 2% of the sum insured per day for ICU.",
            "4.2": "Proportionate deduction. If the insured stays in a room with rent above the limit in 4.1, room rent is paid up to the limit, and nursing charges, doctor visit charges, surgeon fees, anaesthetist fees and OT charges are paid in the same proportion as the room rent limit bears to the room rent actually charged. Pharmacy, implants, consumables and diagnostics are not reduced.",
            "4.3": "Cataract sub-limit. Cataract surgery is paid up to INR 40,000 per eye, inclusive of all charges, after other deductions.",
            "5.1": "Non-payable items. The following are not payable: admission kit, toiletries, attendant charges, documentation charges, gloves, diet charges for attendant, telephone charges, cosmetic charges.",
            "5.2": "Cosmetic treatment, self-inflicted injury and treatment outside India are excluded.",
            "6.1": "A co-payment of 10% applies when the insured person is aged 61 or above at admission, after all other deductions and sub-limits.",
            "6.2": "[v2027.1 Addendum, effective 2027-01-01] A co-payment of 15% applies to claims from a non-network hospital, applied after all other deductions on top of any age co-pay, with total co-pay capped at 30%.",
            "7.1": "Submit the final bill, discharge summary, prescriptions, investigation reports and the member ID within 30 days of discharge.",
            "7.4": "Fraud and misrepresentation. Claims supported by duplicate, altered or inconsistent documents will be investigated and may be denied.",
        },
    },
    "family": {
        "display_name": "Starr Family Floater",
        "uin": "STHHLIP26001V06",
        "room_rent_mode": "fixed",
        "normal_room_fixed": 6000,
        "icu_room_fixed": 12000,
        "cataract_sublimit": 35000,
        "age_copay_rate": 0.0,
        "age_copay_min_age": 999,
        "clauses": {
            "1.1": "Hospitalisation means admission for at least 24 consecutive hours, except day care procedures listed in Annexure II.",
            "1.2": "Network hospital means a hospital empanelled with Starr Health.",
            "1.3": "Sum insured is the maximum amount payable in a policy year.",
            "2.1": "In-patient treatment: room rent, nursing, doctor and surgeon fees, OT charges, medicines, implants, consumables and diagnostics incurred during hospitalisation, subject to the limits in Section 4.",
            "3.1": "Initial waiting period. Expenses for any illness contracted within 30 days of the first policy start date are not payable. This does not apply to accidents.",
            "3.2": "Specific waiting period. Treatment of cataract, inguinal hernia, knee replacement, hysterectomy and kidney stones is payable only after 24 months of continuous coverage from the first policy start date.",
            "4.1": "Room rent limit. Room rent is payable up to INR 6,000 per day for a normal room and INR 12,000 per day for ICU.",
            "4.2": "Proportionate deduction. If the insured stays in a room with rent above the limit in 4.1, room rent is paid up to the limit, and nursing charges, doctor visit charges, surgeon fees, anaesthetist fees and OT charges are paid in the same proportion as the room rent limit bears to the room rent actually charged. Pharmacy, implants, consumables and diagnostics are not reduced.",
            "4.3": "Cataract sub-limit. Cataract surgery is paid up to INR 35,000 per eye, inclusive of all charges, after other deductions.",
            "5.1": "Non-payable items. The following are not payable: admission kit, toiletries, attendant charges, documentation charges, gloves, diet charges for attendant, telephone charges, cosmetic charges.",
            "5.2": "Cosmetic treatment, self-inflicted injury and treatment outside India are excluded.",
            "6.1": "No age co-payment applies.",
            "6.2": "[v2027.1 Addendum, effective 2027-01-01] A co-payment of 15% applies to claims from a non-network hospital, applied after all other deductions on top of any age co-pay, with total co-pay capped at 30%.",
            "7.1": "Submit the final bill, discharge summary, prescriptions, investigation reports and the member ID within 30 days of discharge.",
            "7.4": "Fraud and misrepresentation. Claims supported by duplicate, altered or inconsistent documents will be investigated and may be denied.",
        },
    },
    "senior": {
        "display_name": "Starr Senior Care",
        "uin": "STHHLIP26001V06",
        "room_rent_mode": "fixed",
        "normal_room_fixed": 5000,
        "icu_room_fixed": 10000,
        "cataract_sublimit": 30000,
        "age_copay_rate": 0.20,
        "age_copay_min_age": 0,
        "clauses": {
            "1.1": "Hospitalisation means admission for at least 24 consecutive hours, except day care procedures listed in Annexure II.",
            "1.2": "Network hospital means a hospital empanelled with Starr Health.",
            "1.3": "Sum insured is the maximum amount payable in a policy year.",
            "2.1": "In-patient treatment: room rent, nursing, doctor and surgeon fees, OT charges, medicines, implants, consumables and diagnostics incurred during hospitalisation, subject to the limits in Section 4.",
            "3.1": "Initial waiting period. Expenses for any illness contracted within 30 days of the first policy start date are not payable. This does not apply to accidents.",
            "3.2": "Specific waiting period. Treatment of cataract, inguinal hernia, knee replacement, hysterectomy and kidney stones is payable only after 24 months of continuous coverage from the first policy start date.",
            "4.1": "Room rent limit. Room rent is payable up to INR 5,000 per day for a normal room and INR 10,000 per day for ICU.",
            "4.2": "Proportionate deduction. If the insured stays in a room with rent above the limit in 4.1, room rent is paid up to the limit, and nursing charges, doctor visit charges, surgeon fees, anaesthetist fees and OT charges are paid in the same proportion as the room rent limit bears to the room rent actually charged. Pharmacy, implants, consumables and diagnostics are not reduced.",
            "4.3": "Cataract sub-limit. Cataract surgery is paid up to INR 30,000 per eye, inclusive of all charges, after other deductions.",
            "5.1": "Non-payable items. The following are not payable: admission kit, toiletries, attendant charges, documentation charges, gloves, diet charges for attendant, telephone charges, cosmetic charges.",
            "5.2": "Cosmetic treatment, self-inflicted injury and treatment outside India are excluded.",
            "6.1": "A co-payment of 20% applies to every admissible claim, after all other deductions and sub-limits.",
            "6.2": "[v2027.1 Addendum, effective 2027-01-01] A co-payment of 15% applies to claims from a non-network hospital, applied after all other deductions on top of any age co-pay, with total co-pay capped at 30%.",
            "7.1": "Submit the final bill, discharge summary, prescriptions, investigation reports and the member ID within 30 days of discharge.",
            "7.4": "Fraud and misrepresentation. Claims supported by duplicate, altered or inconsistent documents will be investigated and may be denied.",
        },
    },
}

DAYCARE_ADDENDUM_CLAUSE = (
    "[v2027.1 Addendum, effective 2027-01-01] Day-care procedures (finished in under 24 hours: "
    "cataract surgery, dialysis, chemotherapy, lithotripsy/kidney stones, tonsillectomy, and "
    "endoscopic procedures) are covered without the 24-hour hospitalisation rule. Room-rent "
    "capping (4.1) and proportionate deduction (4.2) do not apply. Non-payables (5.1), waiting "
    "periods (3.1, 3.2), cataract sub-limit (4.3), and co-pay (6.1, 6.2) still apply."
)


def get_clause_quote(plan_key: str, clause_id: str) -> str:
    spec = POLICY_SPECS.get(plan_key, POLICY_SPECS["smart"])
    if clause_id == "1.1-DC":
        return DAYCARE_ADDENDUM_CLAUSE
    return spec["clauses"].get(clause_id, "")
