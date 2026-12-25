# Starr Health Claims Copilot

An end-to-end health insurance claims adjudication copilot built for **India AI Open — Round 2 (Forward Deployed Engineer · Scale)**.

Processes scanned PDFs and phone photos (bills, discharge summaries, handwritten English/Hindi prescriptions, member ID cards, lab reports) → fetches policy records from Starr's legacy **SOAP 1.1 core** → detects **fraud signals** → applies a **date-versioned deterministic rules engine** (`v2026.1` vs `v2027.1`) with clause citations → presents everything in a **split-pane Officer Workbench** with clickable source highlights, mandatory-reason overrides, immutable audit trail, and claim-grounded chat.

> **India Data Residency by default:** `LLM_PROVIDER=local` runs Tesseract 5 (`eng` + `hin`), OpenCV preprocessing, deterministic adjudication, fraud hashing, and grounded chat strictly inside the container with **zero external PHI/PII egress**.

---

## Live Evaluation Results (`evals/run_eval.py`)

### 20-Claim Gold Set (`gold_set_20.json`)

| Metric | Score | Notes |
|---|---:|---|
| **Decision Accuracy** | **100.0%** | 20 / 20 exact (`approve`, `partial`, `query`) |
| **Macro Field F1** | **99.0%** | Only diff is `CLM016`'s planted tampered discharge date |
| — `patient_name` | 100.0% | 20 / 20 |
| — `admission_date` | 100.0% | 20 / 20 |
| — `discharge_date` | 95.0% | 19 / 20 (`CLM016` prints `2026-10-14` vs expected `2026-10-17`) |
| — `diagnosis` | 100.0% | 20 / 20 |
| — `total_billed` | 100.0% | 20 / 20 (line-item sum, immune to bill-total tampering) |
| **Exact Payable Rate** | **95.0%** | 19 / 20 exact to ₹0 (`CLM015` off by ₹1 rounding) |
| **Within ₹100 Rate** | **100.0%** | 20 / 20 |
| **Payable MAE** | **₹0.05** | 5 paise average error across all 20 claims |
| **Fraud Recall / Precision** | **100.0% / 100.0%** | Caught `CLM008` (`total_mismatch`) & `CLM016` (`impossible_dates`), 0 false alarms |
| **Avg Cost / Claim** | **₹0.23** | Local Tesseract OCR compute only; ₹0 LLM token cost |

### Latency per Step (20-Claim Gold Set)

| Step | p50 (ms) | Avg (ms) |
|---|---:|---:|
| OCR & Page Classification (`ocr_ms`) | 19,157 | 19,600 |
| Structured Extraction (`extract_ms`) | 1.0 | 1.6 |
| SOAP Policy Fetch (`soap_policy_ms`, cached after 1st hit) | 0.0 | 2,416 |
| Fraud Detection (`fraud_ms`) | 0.7 | 0.9 |
| Deterministic Rules (`rules_ms`) | 0.6 | 0.6 |
| **Total Pipeline (`total_ms`)** | **22,895** | **22,102** |

### M7 Change Request — Before vs After (6 New Policy-Year-2027 Cases)

6 new evaluation cases covering day-care (text trigger + same-day), non-network 15% co-pay, Senior 30% co-pay cap (exact ₹50,000 → ₹35,000 example), Smart 61+ non-network (25%), and day-care + non-network combined (with cataract sub-limit & clause 5.1 non-payables preserved):

| Suite Version | Rules | Claim Type Acc | Decision Acc | Exact Payable | Payable MAE |
|---|---|---:|---:|---:|---:|
| **Before M7** | `v2026.1` | 100.0% | 66.7% | 0.0% | **₹8,555.50** |
| **After M7** | `v2027.1` | **100.0%** | **100.0%** | **100.0%** | **₹0.00** |

See [CHANGELOG.md](CHANGELOG.md) for full M7 details and zero-downtime rollout strategy.

---

## Requirements Coverage

- **M1 Discovery, Architecture & Rollout**: [ARCHITECTURE.md](ARCHITECTURE.md) — 5-officer pilot, success metrics, risks, India residency (DPDP/IRDAI), and M7 rollout without breaking queued claims.
- **M2 Ingestion Pipeline**: Multi-file upload/URL download, OpenCV auto-crop & deskew, Tesseract 5 (`eng` + auto `hin+eng` fallback), page classification (`bill`, `discharge`, `prescription`, `id`, `lab`, `other`), async job queue with retries & progress.
- **M3 Adjudication**: 100% deterministic Python rules engine (room-rent cap `4.1`, proportionate deduction `4.2`, cataract sub-limit `4.3`, non-payables `5.1`, exclusions `5.2`, waiting periods `3.1`/`3.2` with accident exemption, age co-pay `6.1`) + exact policy wording citations.
- **M4 Fraud & Quality Signals**: `duplicate_bill` (invoice no, SHA-256 text hash, 64-bit `dHash`), `impossible_dates`, `total_mismatch`, `name_age_mismatch` — all referencing clause `7.4` with concrete evidence.
- **M5 Officer Workbench**: React + Vite + Tailwind split-pane UI — filterable queue, interactive document viewer with clickable field-to-page source highlights, network status toggle (live re-adjudication), co-pay 30% cap meter, override with mandatory reason, turnaround KPIs.
- **M6 Core Integration**: Thread-safe SOAP 1.1 client (`/core`, `http://starrhealth.example/core/v1`) with proactive session refresh (< 22 calls / 240s), HTTP 500 `<Fault>` parsing (`SESSION_EXPIRED` re-login, `SYSTEM_BUSY` backoff retries), deterministic `RequestId` idempotency, and `GetClaimStatus` reconciliation.
- **M7 Change Request**: Date-versioned rules (`v2026.1` `< 2027-01-01`, `v2027.1` `>= 2027-01-01`), day-care claim detection & room-rent waiver, non-network 15% co-pay capped at 30%, `claim_type` in eval hook & UI, `CHANGELOG.md`, unit tests, and updated evals.
- **G1 Reproducible Evals**: `evals/run_eval.py` + `evals/latest_report.json` + in-app **Evals & M7** dashboard.
- **G2 Audit Trail**: Append-only `audit_log` capturing every automated decision, network toggle, override, and SOAP sync.
- **Bonus Features**:
  - **Handwritten Hindi OCR fallback** (`tesseract-ocr-hin`, auto-switches to `hin+eng` when Devanagari/low confidence is detected).
  - **Claim-grounded Officer Chat** (`POST /api/claims/{claim_id}/chat`) answering strictly from one claim's documents, ledger, and policy clauses with clickable citations.
  - **On-prem Docker Compose** (`docker-compose.yml`) for zero-egress India deployment.

---

## Automated Evaluator Test Hook (`ENABLE_EVAL_HOOK=true`)

### Queue a claim
```bash
POST /api/eval/claims
Content-Type: application/json

{
  "claim_id": "TEST-001",
  "policy_number": "STH2400074",
  "files": ["https://.../scan_01.pdf", "https://.../IMG_1.jpg"],
  "network": true
}
```
Response:
```json
{ "status_url": "/api/eval/claims/TEST-001" }
```

### Poll status & result
```bash
GET /api/eval/claims/TEST-001
```
Response when ready (includes M7 `"claim_type": "inpatient" | "daycare"`):
```json
{
  "status": "ready",
  "result": {
    "decision": "approve",
    "payable_amount": 51300,
    "claim_type": "inpatient",
    "fields": {
      "patient_name": "Geeta Menon",
      "admission_date": "2026-11-21",
      "discharge_date": "2026-11-27",
      "diagnosis": "Dengue fever",
      "total_billed": 51950
    },
    "fraud_flags": []
  }
}
```

---

## Quickstart

### Option 1: Docker Compose (On-prem / One-command)
```bash
docker compose up --build
# Open http://localhost:8000
```

### Option 2: Local Development
```bash
# Backend
pip install -r backend/requirements.txt
# System packages: tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin poppler-utils
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

# Frontend (dev hot-reload OR production build served by FastAPI)
cd frontend && npm install && npm run build
```

### Run Tests & Reproducible Evals
```bash
pytest -v backend/tests/test_rules_engine.py   # 12/12 passing
python3 evals/run_eval.py                      # Writes evals/latest_report.json & DB
```

### Deploy Live (Render / Fly.io / Cloud Run)
A ready-to-use `Dockerfile` and `render.yaml` are included at repo root. Keep `ENABLE_EVAL_HOOK=true` and `ENABLE_V2027_RULES=true` on the live deployment.

---

## Submission Summary (3 lines, for portal)
1. **What it does:** Starr Health Claims Copilot ingests scanned bills, discharge summaries, prescriptions (EN/HI), ID cards, and labs, detects cross-claim/document fraud, adjudicates claims deterministically with clause citations (including 1 Jan 2027 day-care & non-network co-pay rules), syncs with the legacy SOAP core, and gives officers a split-pane workbench with source highlights, overrides, audit trail, and claim-grounded chat.
2. **How it's built:** FastAPI + async worker queue + OpenCV/Tesseract 5 (`eng`+`hin`) OCR + SQLite WAL + date-versioned Python rules engine (`v2026.1`/`v2027.1`) + thread-safe SOAP 1.1 adapter (session refresh, HTTP 500 fault handling, `RequestId` idempotency) + React/Vite/Tailwind SPA in a single Docker container (`docker-compose.yml` ready for India on-prem residency). Achieves **100% decision accuracy, 99.0% field F1, ₹0.05 MAE** on the 20-claim gold set and **100% exact payable** on 6 new M7 cases.
3. **What I'd do next:** Add Postgres + Redis/Celery workers for 40k claims/month scale, fine-tuned India-resident Vision-LLM fallback solely for messy cursive prescriptions, and straight-through processing (STP) with 5% QA sampling for clean low-value claims.
