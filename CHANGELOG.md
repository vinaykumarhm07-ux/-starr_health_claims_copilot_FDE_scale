# Changelog

All notable changes to the **Starr Health Claims Copilot** are documented here.

## [1.1.0] — 2026-12-25 (M7 Change Request: Policy Year 2027 Rules)

### Why
Starr Health approved two policy-year changes effective for claims with an **admission date on or after `2027-01-01`**. Claims admitted before `2027-01-01` must continue under the existing `v2026.1` rules without breaking in-flight claims already in the queue.

### What Changed
1. **Date-versioned deterministic rules router (`backend/app/rules_engine.py`)**
   - Added `select_rules_version(admission_date)` routing strictly by admission date:
     - `admission_date < 2027-01-01` → `v2026.1`
     - `admission_date >= 2027-01-01` → `v2027.1`
   - Guarded behind feature flag `ENABLE_V2027_RULES` (default `true`) and configurable `RULES_V2027_EFFECTIVE_DATE=2027-01-01`.
   - Every claim persists its `rules_version` so in-flight claims remain auditable and unchanged during rollout.

2. **New claim type: Day-care procedures (`1.1-DC`)**
   - Added `detect_claim_type()` classifying a claim as `"daycare"` when the discharge summary mentions `"day care"` / `"day-care"`, OR admission date equals discharge date (same-day procedure under 24 hours). Otherwise `"inpatient"`.
   - Under `v2027.1`, day-care claims skip room-rent capping (`Clause 4.1`) and proportionate deduction (`Clause 4.2`).
   - Non-payable items (`5.1`), waiting periods (`3.1`, `3.2`), cataract sub-limit (`4.3`), and co-pay (`6.1`, `6.2`) continue to apply.
   - Surfaced `claim_type` in the officer workbench header, queue filters, adjudication reason text, and the `/api/eval/claims/{claim_id}` response (`"claim_type": "inpatient" | "daycare"`).

3. **New co-pay rule: Non-network hospital surcharge (`Clause 6.2`)**
   - Uses `"network": true | false` from `/api/eval/claims` and persists it on the claim.
   - Added an interactive **Network / Non-network / Unknown** selector in the Officer Workbench (`PATCH /api/claims/{claim_id}/network`) that immediately re-runs deterministic adjudication and logs the change to the audit trail.
   - Under `v2027.1`, `network == false` adds **15% co-pay** after all deductions and sub-limits, stacked on top of any age co-pay (Smart 10% at 61+, Senior 20%), **capped at 30% total co-pay** (e.g., Senior non-network on ₹50,000 payable = 30% co-pay → ₹35,000 paid).

4. **Tests & Evaluation**
   - Added 12 pytest unit tests in `backend/tests/test_rules_engine.py` including `2026-12-31` vs `2027-01-01` cut-off boundary tests, day-care text/same-day detection, cataract sub-limit preservation, non-network co-pay stacking, and the exact Senior 30% cap example.
   - Extended `evals/run_eval.py` with **6 new M7 cases** (day-care text, same-day lithotripsy, Senior non-network 30% cap, Smart 61+ non-network, day-care + non-network combined, and day-care cataract + non-network Senior) and recorded before (`v2026.1`) vs after (`v2027.1`) numbers in `README.md`.

### Zero-Downtime Rollout Strategy
- Deployed **versioned side-by-side** (`v2026.1` and `v2027.1` coexist in the same binary).
- No migration mutates existing queued/ready pre-2027 claims; every claim is stamped with its `rules_version` at adjudication time.
- Feature flag `ENABLE_V2027_RULES` enables instant rollback to `v2026.1` if anomalies appear during pilot.

## [1.0.0] — 2026-12-25 (Initial Release)
- Full ingestion pipeline (`OpenCV` crop/deskew + `Tesseract 5` eng/hin + page classifier + field provenance).
- Deterministic rules engine for Starr Smart Health, Family Floater, and Senior Care.
- Cross-claim and cross-document fraud signals (`duplicate_bill`, `impossible_dates`, `total_mismatch`, `name_age_mismatch`).
- Split-pane Officer Workbench with source highlights, override audit trail, and claim-grounded chat.
- Thread-safe SOAP 1.1 core adapter with session refresh, HTTP 500 SOAP fault parsing, retries, and `RequestId` idempotency.
- Docker Compose on-prem packaging and reproducible 20-claim gold evaluation harness.
