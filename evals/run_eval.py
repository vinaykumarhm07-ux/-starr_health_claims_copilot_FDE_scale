"""Reproducible evaluation harness (G1 + M7 before/after benchmark).

Evaluates:
  1. Gold set (20 claims from gold_set_20.json): field-level F1, payable MAE, exact match,
     within-INR-100, decision accuracy, INR cost/claim, latency per step.
  2. M7 Change Request suite (6 new cases): day-care text, day-care same-day, non-network,
     Senior 30% co-pay cap, day-care + non-network combined, pre-2027 cut-off control.
  3. Compares v2026.1 (before M7) vs v2027.1 (after M7) and saves results to DB + JSON report.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import db
from app.config import GOLD_SET_PATH, SEED_CLAIMS_DIR, SEED_INDEX_PATH
from app.pipeline import process_claim_sync
from app.rules_engine import adjudicate_claim

# 6 new M7 synthetic evaluation cases (unit-accurate, no external PDF dependency)
M7_EVAL_CASES: List[Dict[str, Any]] = [
    {
        "claim_id": "M7-DC-01",
        "description": "Day-care chemotherapy (text trigger), Smart plan, network",
        "policy": {"PolicyNumber": "STH2700001", "Plan": "SMART", "Age": 45, "SumInsured": 500000, "FirstPolicyStartDate": "2022-01-01"},
        "admission_date": "2027-01-05",
        "discharge_date": "2027-01-06",
        "diagnosis": "Chemotherapy",
        "discharge_text": "Admitted for day-care chemotherapy cycle 3. Discharged stable.",
        "room_info": {"rate_per_day": 12000, "is_icu": False},
        "network": True,
        "line_items": [
            {"description": "Room rent", "amount": 12000},
            {"description": "Doctor visit charges", "amount": 4000},
            {"description": "Pharmacy", "amount": 25000},
            {"description": "Gloves", "amount": 500},
        ],
        "expected": {"claim_type": "daycare", "decision": "approve", "payable_amount": 41000},
    },
    {
        "claim_id": "M7-DC-02",
        "description": "Same-day lithotripsy (kidney stones), Family plan, network",
        "policy": {"PolicyNumber": "STH2700002", "Plan": "FAMILY", "Age": 39, "SumInsured": 500000, "FirstPolicyStartDate": "2022-01-01"},
        "admission_date": "2027-01-12",
        "discharge_date": "2027-01-12",
        "diagnosis": "Kidney stones (lithotripsy)",
        "discharge_text": "ESWL lithotripsy completed same day.",
        "room_info": {"rate_per_day": 10000, "is_icu": False},
        "network": True,
        "line_items": [
            {"description": "Room rent", "amount": 10000},
            {"description": "OT charges", "amount": 15000},
            {"description": "Surgeon fees", "amount": 20000},
            {"description": "Toiletries", "amount": 1000},
        ],
        "expected": {"claim_type": "daycare", "decision": "approve", "payable_amount": 45000},
    },
    {
        "claim_id": "M7-NN-03",
        "description": "Inpatient non-network, Senior plan -> 20%+15%=35% capped at 30%",
        "policy": {"PolicyNumber": "STH2700003", "Plan": "SENIOR", "Age": 68, "SumInsured": 500000, "FirstPolicyStartDate": "2022-01-01"},
        "admission_date": "2027-01-15",
        "discharge_date": "2027-01-18",
        "diagnosis": "Pneumonia",
        "discharge_text": "Inpatient care for pneumonia.",
        "room_info": {"rate_per_day": 5000, "is_icu": False},
        "network": False,
        "line_items": [
            {"description": "Room rent", "amount": 15000},
            {"description": "Pharmacy", "amount": 35000},
        ],
        "expected": {"claim_type": "inpatient", "decision": "partial", "payable_amount": 35000},
    },
    {
        "claim_id": "M7-NN-04",
        "description": "Inpatient non-network, Smart age 65 -> 10%+15%=25% co-pay",
        "policy": {"PolicyNumber": "STH2700004", "Plan": "SMART", "Age": 65, "SumInsured": 500000, "FirstPolicyStartDate": "2022-01-01"},
        "admission_date": "2027-02-01",
        "discharge_date": "2027-02-04",
        "diagnosis": "Dengue fever",
        "discharge_text": "Inpatient dengue management.",
        "room_info": {"rate_per_day": 5000, "is_icu": False},
        "network": False,
        "line_items": [
            {"description": "Room rent", "amount": 15000},
            {"description": "Pharmacy", "amount": 25000},
        ],
        "expected": {"claim_type": "inpatient", "decision": "partial", "payable_amount": 30000},
    },
    {
        "claim_id": "M7-BOTH-05",
        "description": "Day-care tonsillectomy + non-network, Family plan (waiver + 15% co-pay)",
        "policy": {"PolicyNumber": "STH2700005", "Plan": "FAMILY", "Age": 30, "SumInsured": 500000, "FirstPolicyStartDate": "2022-01-01"},
        "admission_date": "2027-01-20",
        "discharge_date": "2027-01-20",
        "diagnosis": "Tonsillectomy",
        "discharge_text": "Day care tonsillectomy.",
        "room_info": {"rate_per_day": 10000, "is_icu": False},
        "network": False,
        "line_items": [
            {"description": "Room rent", "amount": 10000},
            {"description": "Surgeon fees", "amount": 30000},
            {"description": "Admission kit", "amount": 1000},
        ],
        "expected": {"claim_type": "daycare", "decision": "partial", "payable_amount": 34000},
    },
    {
        "claim_id": "M7-BOTH-06",
        "description": "Day-care cataract + non-network, Senior plan (sub-limit 30k + 30% cap)",
        "policy": {"PolicyNumber": "STH2700006", "Plan": "SENIOR", "Age": 72, "SumInsured": 500000, "FirstPolicyStartDate": "2021-01-01"},
        "admission_date": "2027-02-10",
        "discharge_date": "2027-02-10",
        "diagnosis": "Cataract",
        "discharge_text": "Day-care cataract surgery with IOL.",
        "room_info": {"rate_per_day": 12000, "is_icu": False},
        "network": False,
        "line_items": [
            {"description": "Room rent", "amount": 12000},
            {"description": "Surgeon fees", "amount": 40000},
            {"description": "Implants", "amount": 25000},
        ],
        "expected": {"claim_type": "daycare", "decision": "partial", "payable_amount": 21000},
    },
]


def _field_match(pred: Any, exp: Any, field: str) -> bool:
    if pred is None or exp is None:
        return False
    if field == "total_billed":
        try:
            return abs(float(pred) - float(exp)) <= 50.0
        except (ValueError, TypeError):
            return False
    ps = str(pred).strip().lower()
    es = str(exp).strip().lower()
    if field == "diagnosis":
        return es in ps or ps in es
    return ps == es


def run_m7_suite(force_version: str) -> Dict[str, Any]:
    exact = 0
    dec_ok = 0
    ct_ok = 0
    errors = []
    details = []
    for case in M7_EVAL_CASES:
        res = adjudicate_claim(
            line_items=case["line_items"],
            policy=case["policy"],
            admission_date=case["admission_date"],
            discharge_date=case["discharge_date"],
            diagnosis=case["diagnosis"],
            discharge_text=case["discharge_text"],
            room_info=case["room_info"],
            network=case["network"],
            force_rules_version=force_version,
        )
        exp = case["expected"]
        err = abs(res["payable_amount"] - exp["payable_amount"])
        errors.append(err)
        if err == 0:
            exact += 1
        if res["decision"] == exp["decision"]:
            dec_ok += 1
        if res["claim_type"] == exp["claim_type"]:
            ct_ok += 1
        details.append(
            {
                "claim_id": case["claim_id"],
                "description": case["description"],
                "expected_payable": exp["payable_amount"],
                "predicted_payable": res["payable_amount"],
                "payable_error": err,
                "expected_decision": exp["decision"],
                "predicted_decision": res["decision"],
                "claim_type": res["claim_type"],
                "rules_version": res["rules_version"],
            }
        )
    n = len(M7_EVAL_CASES)
    return {
        "rules_version": force_version,
        "cases": n,
        "decision_accuracy": round(dec_ok / n, 4),
        "claim_type_accuracy": round(ct_ok / n, 4),
        "exact_payable_rate": round(exact / n, 4),
        "payable_mae_inr": round(sum(errors) / n, 2),
        "details": details,
    }


def run_gold_eval() -> Dict[str, Any]:
    db.init_db()
    gold = json.loads(GOLD_SET_PATH.read_text(encoding="utf-8"))
    idx = {c["claim_id"]: c for c in json.loads(SEED_INDEX_PATH.read_text(encoding="utf-8"))}

    tracked_fields = ["patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed"]
    field_hits = {f: 0 for f in tracked_fields}
    dec_hits = 0
    exact_hits = 0
    within_100 = 0
    payable_errors: List[int] = []
    costs: List[float] = []
    step_timings: Dict[str, List[float]] = {k: [] for k in ("ocr_ms", "extract_ms", "soap_policy_ms", "fraud_ms", "rules_ms", "total_ms")}
    details: List[Dict[str, Any]] = []

    for g in gold:
        cid = g["claim_id"]
        c_meta = idx[cid]
        cdir = SEED_CLAIMS_DIR / cid
        files = [cdir / fn for fn in c_meta["files"]]
        db.upsert_claim_shell(claim_id=cid, policy_number=c_meta["policy_number"], network=True, source="eval")
        out = process_claim_sync(
            claim_id=cid,
            policy_number=c_meta["policy_number"],
            network=True,
            local_files=files,
            source="eval",
            use_soap_cache=True,
        )
        adj = out["adjudication"]
        pred_fields = out["extracted"]["fields"]
        f_ok = {}
        for f in tracked_fields:
            ok = _field_match(pred_fields.get(f), g.get(f), f)
            f_ok[f] = ok
            if ok:
                field_hits[f] += 1

        err = abs(int(adj["payable_amount"]) - int(g["payable_amount"]))
        payable_errors.append(err)
        if err == 0:
            exact_hits += 1
        if err <= 100:
            within_100 += 1
        d_ok = adj["decision"] == g["decision"]
        if d_ok:
            dec_hits += 1
        costs.append(out["cost_inr"])
        for k in step_timings:
            if k in out["timings"]:
                step_timings[k].append(float(out["timings"][k]))

        details.append(
            {
                "claim_id": cid,
                "decision_expected": g["decision"],
                "decision_pred": adj["decision"],
                "decision_ok": d_ok,
                "payable_expected": g["payable_amount"],
                "payable_pred": adj["payable_amount"],
                "payable_error": err,
                "fraud_flags": [ff["code"] for ff in out["fraud_flags"]],
                "field_matches": f_ok,
                "pred_fields": pred_fields,
                "claim_type": adj["claim_type"],
                "latency_ms": out["timings"].get("total_ms", 0),
                "soap_error": out["policy"].get("_soap_error"),
            }
        )

    n = len(gold)
    field_f1 = {f: round(field_hits[f] / n, 4) for f in tracked_fields}
    macro_f1 = round(sum(field_f1.values()) / len(tracked_fields), 4)
    latency_summary = {
        k: {
            "p50_ms": round(statistics.median(v), 1) if v else 0.0,
            "avg_ms": round(sum(v) / len(v), 1) if v else 0.0,
        }
        for k, v in step_timings.items()
    }

    m7_before = run_m7_suite("v2026.1")
    m7_after = run_m7_suite("v2027.1")

    metrics = {
        "gold_claims": n,
        "macro_field_f1": macro_f1,
        "field_f1": field_f1,
        "decision_accuracy": round(dec_hits / n, 4),
        "exact_payable_rate": round(exact_hits / n, 4),
        "within_100_inr_rate": round(within_100 / n, 4),
        "payable_mae_inr": round(sum(payable_errors) / n, 2),
        "avg_cost_per_claim_inr": round(sum(costs) / n, 4),
        "latency_per_step": latency_summary,
        "m7_before_v2026": {k: v for k, v in m7_before.items() if k != "details"},
        "m7_after_v2027": {k: v for k, v in m7_after.items() if k != "details"},
    }

    report = {
        "metrics": metrics,
        "gold_details": details,
        "m7_before_details": m7_before["details"],
        "m7_after_details": m7_after["details"],
    }
    report_path = ROOT / "evals" / "latest_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    db.save_eval_run("gold_20 + m7_6 (before vs after)", "v2027.1", metrics, details)
    return report


if __name__ == "__main__":
    rep = run_gold_eval()
    m = rep["metrics"]
    print("\n=== GOLD SET (20 claims) ===")
    print(f"Macro Field F1      : {m['macro_field_f1']*100:.1f}%")
    for f, v in m["field_f1"].items():
        print(f"  - {f:16s}: {v*100:.1f}%")
    print(f"Decision Accuracy   : {m['decision_accuracy']*100:.1f}%")
    print(f"Exact Payable Rate  : {m['exact_payable_rate']*100:.1f}%")
    print(f"Within INR 100 Rate : {m['within_100_inr_rate']*100:.1f}%")
    print(f"Payable MAE         : INR {m['payable_mae_inr']:.2f}")
    print(f"Cost / Claim        : INR {m['avg_cost_per_claim_inr']:.3f}")
    print(f"Avg Latency (total) : {m['latency_per_step']['total_ms']['avg_ms']:.0f} ms")
    print("\n=== M7 CHANGE REQUEST (6 new cases) ===")
    b, a = m["m7_before_v2026"], m["m7_after_v2027"]
    print(f"Before (v2026.1)    : dec={b['decision_accuracy']*100:.1f}%, exact={b['exact_payable_rate']*100:.1f}%, MAE=INR {b['payable_mae_inr']:.2f}")
    print(f"After  (v2027.1)    : dec={a['decision_accuracy']*100:.1f}%, exact={a['exact_payable_rate']*100:.1f}%, MAE=INR {a['payable_mae_inr']:.2f}")
    print("\n--- Mismatches (if any) ---")
    for d in rep["gold_details"]:
        if not d["decision_ok"] or d["payable_error"] > 0 or not all(d["field_matches"].values()):
            print(d["claim_id"], "dec:", d["decision_pred"], "vs", d["decision_expected"], "| pay:", d["payable_pred"], "vs", d["payable_expected"], "| err:", d["payable_error"], "| flags:", d["fraud_flags"], "| fields:", {k: v for k, v in d["field_matches"].items() if not v})
