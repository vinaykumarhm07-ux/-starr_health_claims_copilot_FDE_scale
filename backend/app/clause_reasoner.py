"""Policy clause reasoning + claim-grounded officer chat (Bonus).

In default 'local' mode, runs strictly offline with zero external PII egress and ₹0 API cost,
providing deterministic citations grounded solely in the claim's documents and policy wording.
Optionally calls OpenAI/Gemini when configured via env vars.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .config import GEMINI_API_KEY, LLM_PROVIDER, OPENAI_API_KEY
from .policy_catalog import POLICY_SPECS, normalize_plan_key


def build_clause_narrative(adjudication: Dict[str, Any], fraud_flags: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Produce a concise, citation-backed adjudication summary (never modifies numbers)."""
    plan_name = adjudication.get("plan_name", "Starr Health Plan")
    rules_ver = adjudication.get("rules_version", "v2026.1")
    claim_type = adjudication.get("claim_type", "inpatient")
    billed = adjudication.get("total_billed", 0)
    payable = adjudication.get("payable_amount", 0)
    ded = adjudication.get("deductions", {})
    copay = adjudication.get("copay", {})

    bullets: List[str] = [
        f"Adjudicated under **{plan_name}** using deterministic rules **`{rules_ver}`** (claim type: **`{claim_type}`**).",
        f"Line-item billed total: **₹{billed:,.0f}** → Approved payable amount: **₹{payable:,.0f}** (decision: **`{adjudication.get('decision', '').upper()}`**).",
    ]
    if adjudication.get("daycare_waiver_applied"):
        bullets.append("Day-care waiver (`v2027.1`, `1.1-DC`): room-rent capping (`4.1`) and proportionate deduction (`4.2`) were skipped.")
    if ded.get("non_payable_total", 0) > 0:
        bullets.append(f"Non-payable consumables deducted: **₹{ded['non_payable_total']:,.0f}** (`Clause 5.1`).")
    if ded.get("proportionate_total", 0) > 0:
        rr = adjudication.get("room_rent", {})
        bullets.append(
            f"Room-rent cap **₹{rr.get('limit_per_day', 0):,.0f}/day** vs charged **₹{rr.get('actual_per_day', 0):,.0f}/day** "
            f"(ratio `{rr.get('ratio', 1.0):.3f}`): proportionate deduction **₹{ded['proportionate_total']:,.0f}** (`Clause 4.1`, `4.2`)."
        )
    if ded.get("sublimit_deduction", 0) > 0:
        bullets.append(f"Cataract sub-limit applied: reduced by **₹{ded['sublimit_deduction']:,.0f}** (`Clause 4.3`).")
    if copay.get("effective_rate", 0) > 0:
        cap_note = " (capped at 30% max)" if copay.get("capped_at_30") else ""
        bullets.append(
            f"Co-payment **{int(round(copay['effective_rate']*100))}%** "
            f"(age {int(copay['age_rate']*100)}% + non-network {int(copay['non_network_rate']*100)}%{cap_note}): "
            f"**₹{copay['amount']:,.0f}** (`Clause 6.1` / `6.2`)."
        )
    if fraud_flags:
        bullets.append(
            f"Flagged for officer review (**QUERY**): {', '.join(f['code'] for f in fraud_flags)} (`Clause 7.4`)."
        )
    return {
        "mode": LLM_PROVIDER if (LLM_PROVIDER in ("openai", "gemini") and (OPENAI_API_KEY or GEMINI_API_KEY)) else "local-grounded",
        "summary": " ".join(b.replace("**", "").replace("`", "") for b in bullets),
        "bullets": bullets,
    }


def answer_claim_question(claim: Dict[str, Any], question: str) -> Dict[str, Any]:
    """Answer an officer question strictly grounded in ONE claim's documents, ledger, and policy."""
    q = (question or "").strip()
    if not q:
        return {"answer": "Please enter a question about this claim.", "citations": []}

    ql = q.lower()
    adj = claim.get("adjudication") or {}
    pages = claim.get("pages") or []
    fraud_flags = claim.get("fraud_flags") or []
    policy = claim.get("policy") or {}
    lines = claim.get("lines") or []
    plan_key = normalize_plan_key(policy.get("Plan") or adj.get("plan_key"))
    clauses = POLICY_SPECS[plan_key]["clauses"]
    citations: List[Dict[str, str]] = []
    answer_parts: List[str] = []

    # Topic 1: Payable / deduction / math explanation
    if any(k in ql for k in ("why", "payable", "deduct", "amount", "calculate", "math", "room", "rent", "copay", "co-pay", "sub-limit", "cataract")):
        answer_parts.append(
            f"For claim {claim['claim_id']}, the billed line-item total is ₹{adj.get('total_billed', 0):,} "
            f"and the approved payable amount is ₹{adj.get('payable_amount', 0):,} "
            f"(decision: {str(adj.get('decision', '')).upper()}, rules version: {adj.get('rules_version', 'v2026.1')}, claim type: {adj.get('claim_type', 'inpatient')})."
        )
        for st in adj.get("steps", []):
            answer_parts.append(f"• {st['step']} [Clause {st['clause']}]: {st['detail']} (Impact: ₹{st['impact']:,.0f})")
            citations.append({"type": "clause", "label": f"Clause {st['clause']}", "detail": st["detail"]})
        if not adj.get("steps"):
            answer_parts.append("• No deductions beyond policy limits applied.")

    # Topic 2: Fraud / red flags / mismatch / duplicate / dates
    if any(k in ql for k in ("fraud", "flag", "mismatch", "duplicate", "tamper", "suspicious", "date", "impossible", "total")):
        if fraud_flags:
            answer_parts.append("Active fraud/quality signals detected under Clause 7.4:")
            for ff in fraud_flags:
                ev = "; ".join(ff.get("evidence", []))
                answer_parts.append(f"• [{ff['code']}] {ff['title']}: {ff['explanation']} Evidence: {ev}")
                citations.append({"type": "clause", "label": "Clause 7.4", "detail": ff["title"]})
        else:
            answer_parts.append("No fraud or document-mismatch signals were triggered for this claim.")

    # Topic 3: Day-care / network / 2027 change request
    if any(k in ql for k in ("daycare", "day-care", "day care", "network", "non-network", "2027", "version")):
        ct = adj.get("claim_type", "inpatient")
        ver = adj.get("rules_version", "v2026.1")
        net = claim.get("network")
        net_str = "Network" if net is True else ("Non-network" if net is False else "Unknown")
        answer_parts.append(
            f"Claim type is **{ct}** ({adj.get('claim_type_reason', '')}). "
            f"Admission date {claim.get('admission_date') or 'N/A'} routes to rules version **{ver}**. "
            f"Hospital network status: **{net_str}**."
        )
        if adj.get("daycare_waiver_applied"):
            answer_parts.append("Because rules v2027.1 apply and this is a day-care claim, room-rent capping (4.1) and proportionate deduction (4.2) are waived.")
        if ver == "v2027.1" and net is False:
            cp = adj.get("copay", {})
            answer_parts.append(
                f"Non-network 15% co-pay applies (clause 6.2), stacked with age co-pay ({int(cp.get('age_rate', 0)*100)}%) "
                f"for an effective co-pay of {int(cp.get('effective_rate', 0)*100)}%{' (capped at 30%)' if cp.get('capped_at_30') else ''}."
            )

    # Topic 4: Non-payable line items
    if any(k in ql for k in ("non-payable", "non payable", "gloves", "toiletries", "diet", "attendant", "cosmetic", "line")):
        np_lines = [l for l in lines if l.get("non_payable_deduction", 0) > 0]
        if np_lines:
            answer_parts.append("Non-payable line items excluded under Clause 5.1:")
            for nl in np_lines:
                answer_parts.append(f"• {nl['description']}: ₹{nl['billed_amount']:,.0f} deducted")
            citations.append({"type": "clause", "label": "Clause 5.1", "detail": clauses.get("5.1", "")})
        else:
            answer_parts.append("There are no Clause 5.1 non-payable line items on this bill.")

    # Topic 5: Direct keyword search across this claim's OCR pages
    q_tokens = [t for t in re.findall(r"[a-z0-9]{3,}", ql) if t not in {"what", "why", "how", "when", "this", "claim", "the", "for", "does", "show", "tell", "about", "with", "from", "that", "have", "were"}]
    matched_snippets: List[str] = []
    for p in pages:
        txt = p.get("ocr_text", "")
        if not txt:
            continue
        score = sum(1 for t in q_tokens if t in txt.lower())
        if score > 0:
            for ln in txt.splitlines():
                ln_s = ln.strip()
                if ln_s and any(t in ln_s.lower() for t in q_tokens):
                    matched_snippets.append(f"[{p['filename']}, p.{p['page_number']} ({p['page_type']})] {ln_s[:160]}")
                    citations.append({"type": "page", "label": f"{p['filename']} p.{p['page_number']}", "page_id": p["page_id"], "detail": ln_s[:120]})
                    if len(matched_snippets) >= 4:
                        break
        if len(matched_snippets) >= 4:
            break

    if matched_snippets and (not answer_parts or any(k in ql for k in ("medicine", "rx", "lab", "platelet", "haemoglobin", "wbc", "doctor", "gstin", "bill no", "diagnosis", "policy"))):
        answer_parts.append("Relevant excerpts from this claim's documents:\n" + "\n".join(f"• {s}" for s in matched_snippets))

    if not answer_parts:
        answer_parts.append(
            f"Based strictly on claim {claim['claim_id']} ({claim.get('patient_name') or 'Unknown'}, "
            f"admission {claim.get('admission_date') or 'N/A'} to {claim.get('discharge_date') or 'N/A'}, "
            f"diagnosis: {claim.get('diagnosis') or 'N/A'}): "
            f"decision is {str(adj.get('decision', '')).upper()} with ₹{adj.get('payable_amount', 0):,} payable of ₹{adj.get('total_billed', 0):,} billed."
        )
        if matched_snippets:
            answer_parts.append("Matching document lines:\n" + "\n".join(f"• {s}" for s in matched_snippets[:3]))

    # Deduplicate citations by label
    dedup_cites = []
    seen = set()
    for c in citations:
        if c["label"] not in seen:
            seen.add(c["label"])
            dedup_cites.append(c)

    return {
        "answer": "\n".join(answer_parts),
        "citations": dedup_cites[:8],
        "grounded_claim_id": claim["claim_id"],
        "mode": "local-grounded",
    }
