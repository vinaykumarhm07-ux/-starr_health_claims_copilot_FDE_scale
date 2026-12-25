# Architecture, Discovery & Rollout Plan (`M1`)

## 1. Problem Context & Discovery
Starr Health processes **~40,000 health claims/month** (~1,330 claims/day). Each claim requires an officer to read 10–40 pages (bills, discharge summaries, prescriptions, lab reports, member ID cards), verify policy terms in a legacy SOAP core system (2–6s latency, expiring sessions), apply proportionate room-rent deductions/sub-limits/co-pays/non-payables, spot tampering/duplicates, and decide. Current turnaround is **4 days** against mounting regulatory pressure.

### Key Constraints Discovered
- **Data residency**: All PHI/PII must remain inside India (DPDP Act 2023 & IRDAI data localization).
- **Legacy core**: SOAP 1.1 XML over `/core`, 2–6s latency, sessions expire after 5 min or 25 calls, SOAP Faults returned inside HTTP 500, idempotency requires `RequestId`.
- **Mixed document quality**: Scanned PDFs with no embedded text layer, tilted/dark-bordered phone photos, handwritten prescriptions (English + Hindi), tampered bill totals, inverted dates, and cross-claim duplicates.
- **Changing policy rules**: Mid-project M7 change request introducing `v2027.1` rules effective strictly for `admission_date >= 2027-01-01`.

---

## 2. System Architecture

```mermaid
flowchart LR
    A["Multi-file Upload / Eval Hook\nPOST /api/eval/claims"] --> B["Async Job Queue\n(retries, backoff, progress)"]
    B --> C["OpenCV Preprocess\n(auto-crop, deskew, CLAHE)"]
    C --> D["Tesseract 5 OCR\n(eng + auto hin+eng fallback)"]
    D --> E["Page Classifier & Extractor\n(bill, discharge, rx, id, lab\n+ field provenance)"]
    E --> F["SOAP 1.1 Core Adapter\n(session cache, refresh,\nretries, RequestId)"]
    E --> G["Fraud Engine (M4)\nduplicate, dates, totals,\nname/age mismatch"]
    F --> H["Versioned Rules Engine (M3+M7)\nv2026.1 vs v2027.1\n100% deterministic math"]
    G --> H
    H --> I["Clause Reasoner &\nClaim-Grounded Chat"]
    I --> J["SQLite WAL / Postgres\n(Claims, Lines, Immutable Audit)"]
    J --> K["Officer Workbench SPA\n(React + Vite + Tailwind)"]
    K -->|"Override / Push / Reconcile"| F
```

### What Stays Out of the LLM — and Why (Walkthrough Key Point)
| Decision / Step | Owner | Why kept out of the LLM? |
|---|---|---|
| Proportionate room-rent ratio (`4.1`, `4.2`) | Deterministic Python | Exact rupee accuracy, zero hallucination, 100% reproducible |
| Non-payable item deduction (`5.1`) | Deterministic keyword rules | Auditable list, regulator-verifiable |
| Waiting periods (`3.1`, `3.2`) | Deterministic date arithmetic | Binary legal eligibility check |
| Cataract sub-limit (`4.3`) & Sum insured (`1.3`) | Deterministic math | Exact cap enforcement |
| Age co-pay (`6.1`) + Non-network co-pay (`6.2`) + 30% cap | Deterministic math | Exact order of operations after deductions |
| Rules version routing (`v2026.1` vs `v2027.1`) | Deterministic date compare | Guarantees zero drift across cut-off |
| Bill total reconciliation & cross-claim duplicates | Deterministic sum + SHA-256 + dHash | Exact tampering detection, zero false-reassurance |
| Narrative explanation & officer Q&A | Grounded citation layer (optional LLM) | Read-only prose strictly citing computed numbers & clauses |

### How an Officer Can Trust a Number
1. **Field-level provenance**: Every extracted field (`patient_name`, `admission_date`, `discharge_date`, `diagnosis`, `total_billed`) links directly to its exact source file, page number, and OCR snippet—one click jumps the viewer to that page.
2. **Line-by-line ledger**: Every bill line shows `Billed`, `Category`, `Non-payable deduction`, `Proportionate ratio`, `Payable`, and the exact `Clause` citation.
3. **Rule step waterfall**: Co-pay breakdown displays the exact formula (`age % + non-network % → capped at 30%`) and the verbatim clause text from Starr's PDF policy wording.
4. **Immutable audit trail**: Every automated calculation, network-status update, and human override (with mandatory reason) is append-only and timestamped.

---

## 3. Data Residency Approach (India)
- **Default deployment mode (`LLM_PROVIDER=local`)**: **Zero external API calls for PHI/PII.** OCR runs locally via Tesseract 5 (`eng` + `hin`), embeddings/grounding are local, rules are local Python, and storage is local SQLite/Postgres inside the container/VPC.
- **Production India topology**: Deploy containerized app in **AWS `ap-south-1` (Mumbai)** or **GCP `asia-south1` (Mumbai)** or **Starr on-prem** using the provided `docker-compose.yml`.
- **Optional LLM hardening**: If Starr enables an external LLM (`LLM_PROVIDER=openai|gemini`), route via India-resident enterprise endpoints (e.g., Vertex AI `asia-south1`) with PII redaction (masking member name, DOB, policy number) and zero data-retention agreements.
- **Access & audit**: Role-based officer identity recorded on every override and SOAP push; immutable append-only `audit_log` table retained per IRDAI guidelines.

---

## 4. 5-Officer Pilot & Rollout Plan

### Phase 1: Shadow Mode (Days 1–5)
- 5 claims officers process **200–300 real historical/live claims** in parallel with the legacy workflow.
- Copilot runs in recommendation-only mode (no auto-push to SOAP core).
- Measure baseline agreement rate, override rate, fraud precision/recall, and OCR error clusters.

### Phase 2: Assisted Pilot (Weeks 2–3)
- Same 5 officers use the Officer Workbench as their primary review UI with mandatory human sign-off before `SubmitClaimDecision`.
- Enable `Push to SOAP Core` with idempotent `RequestId` and daily `GetClaimStatus` reconciliation.
- Weekly calibration review of every officer override → promote recurring edge cases into deterministic rules + unit tests + eval suite.

### Phase 3: Scaled Rollout (Month 2+)
- Expand to 25 → 100+ officers; introduce straight-through processing (STP) **only** for low-value clean `approve` claims (`< ₹25,000`, zero fraud flags, OCR confidence `>= 90%`, network verified) with random 5% QA sampling.

### Pilot Success Metrics
| Metric | Baseline (Manual) | Pilot Target | Guardrail |
|---|---|---|---|
| Average turnaround time | 4.0 days | **< 4 hours** (p50 < 2h) | SLA breach rate < 2% |
| Officer handling time / claim | ~18 mins | **< 5 mins** | Override rate < 12% |
| Payable amount accuracy (within ₹100) | — | **>= 95%** | Zero silent under/over-payment > ₹1,000 |
| Fraud catch rate (planted cases) | — | **>= 95%** | False alarm rate < 8% |
| SOAP core sync error rate | — | **< 0.5%** | 0 duplicate core submissions (`RequestId`) |
| Variable cost / claim | — | **< ₹1.00** (local OCR) | Predictable infra scaling at 40k/mo |

---

## 5. Rolling Out M7 Without Breaking In-Flight Claims
- **Versioned rules side-by-side**: `v2026.1` and `v2027.1` live together in `rules_engine.py`, selected strictly by `claim.admission_date >= 2027-01-01`.
- **No retroactive mutation**: Claims already queued or ready with admission dates in 2026 remain on `v2026.1` and keep their exact persisted `rules_version` stamp.
- **Instant feature-flag kill switch**: `ENABLE_V2027_RULES=false` reverts routing safely with zero downtime.
- **Officer control for missing data**: When hospital `network` status is unknown from upstream, officers can toggle `Network / Non-network / Unknown` in the workbench to re-adjudicate deterministically with full audit logging.

---

## 6. Key Risks & Mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Poor OCR on handwritten Rx or skewed phone photos | Wrong dates/totals | OpenCV auto-crop/deskew/CLAHE preprocessing, Hindi fallback (`hin+eng`), confidence scoring, one-click officer image inspection |
| Legacy SOAP session expiry / `SYSTEM_BUSY` / HTTP 500 faults | Dropped claims or duplicates | Proactive refresh at 22 calls / 240s, HTTP 500 XML fault parsing, exponential backoff retries, deterministic `RequestId` idempotency |
| Fraud false positives slowing clean claims | Officer fatigue | High-precision thresholds (₹5 total diff, 3-yr age tolerance, fuzzy name match) + explicit clause `7.4` evidence cards |
| Regulatory non-compliance on rule changes | Audit failure | Zero LLM math, date-versioned rules engine, immutable audit trail, reproducible eval suite committed in git |
| Cross-claim duplicate missed across restarts | Double payout | Bill SHA-256 text hash, `bill_no`, and 64-bit `dHash` persisted in DB index |
