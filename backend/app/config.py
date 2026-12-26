"""Environment-driven configuration for Starr Health Claims Copilot."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.getenv("STARR_DATA_DIR", str(BASE_DIR / "runtime_data")))
UPLOAD_DIR = DATA_DIR / "uploads"
RENDER_DIR = DATA_DIR / "rendered"
DB_PATH = Path(os.getenv("STARR_DB_PATH", str(DATA_DIR / "claims.db")))
_raw_db_url = os.getenv("DATABASE_URL", "").strip()
if _raw_db_url.startswith("postgres://"):
    _raw_db_url = "postgresql://" + _raw_db_url[len("postgres://"):]
DATABASE_URL = _raw_db_url
PERSISTENCE_MODE = "postgres" if DATABASE_URL else "sqlite"
POLICY_PDF_DIR = Path(os.getenv("STARR_POLICY_DIR", str(BASE_DIR / "data" / "policies")))
SEED_CLAIMS_DIR = Path(os.getenv("STARR_SEED_CLAIMS_DIR", str(BASE_DIR / "data" / "claims")))
SEED_INDEX_PATH = Path(os.getenv("STARR_SEED_INDEX", str(BASE_DIR / "data" / "claims_index.json")))
GOLD_SET_PATH = Path(os.getenv("STARR_GOLD_SET", str(BASE_DIR / "evals" / "gold_set_20.json")))
POLICY_CACHE_PATH = Path(os.getenv("STARR_POLICY_CACHE", str(DATA_DIR / "policy_cache.json")))
FRONTEND_DIST_DIR = Path(os.getenv("STARR_FRONTEND_DIST", str(BASE_DIR / "frontend" / "dist")))

# Feature flags & security controls
ENABLE_EVAL_HOOK = os.getenv("ENABLE_EVAL_HOOK", "true").lower() in ("1", "true", "yes")
DATA_RESIDENCY_REGION = os.getenv("DATA_RESIDENCY_REGION", "ap-south-1 (India)")
WORKBENCH_API_KEY = os.getenv("WORKBENCH_API_KEY", "").strip()
EVAL_HOOK_TOKEN = os.getenv("EVAL_HOOK_TOKEN", "").strip()
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(15 * 1024 * 1024)))  # 15 MB per file
MAX_UPLOAD_FILES = int(os.getenv("MAX_UPLOAD_FILES", "20"))
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}

# SOAP Core Sandbox (M6)
SOAP_BASE_URL = os.getenv("SOAP_BASE_URL", "https://d1zpa9eaxy19y4.cloudfront.net")
SOAP_ENDPOINT = os.getenv("SOAP_ENDPOINT", f"{SOAP_BASE_URL.rstrip('/')}/core")
SOAP_NAMESPACE = os.getenv("SOAP_NAMESPACE", "http://starrhealth.example/core/v1")
SOAP_USERNAME = os.getenv("SOAP_USERNAME", "sandbox")
SOAP_PASSWORD = os.getenv("SOAP_PASSWORD", "starr-sandbox")
SOAP_TIMEOUT_SEC = float(os.getenv("SOAP_TIMEOUT_SEC", "20"))
SOAP_MAX_RETRIES = int(os.getenv("SOAP_MAX_RETRIES", "3"))
SOAP_SESSION_TTL_SEC = int(os.getenv("SOAP_SESSION_TTL_SEC", "240"))  # refresh before 5 min
SOAP_SESSION_MAX_CALLS = int(os.getenv("SOAP_SESSION_MAX_CALLS", "22"))  # refresh before 25 calls

# Versioned Rules Engine (M7)
RULES_V2027_EFFECTIVE_DATE = os.getenv("RULES_V2027_EFFECTIVE_DATE", "2027-01-01")
ENABLE_V2027_RULES = os.getenv("ENABLE_V2027_RULES", "true").lower() in ("1", "true", "yes")

# Optional LLM / Vision provider (disabled by default for zero-external-PII residency)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "local").lower()  # local | openai | gemini
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# Worker & SLA configuration
WORKER_CONCURRENCY = int(os.getenv("WORKER_CONCURRENCY", "2"))
JOB_MAX_RETRIES = int(os.getenv("JOB_MAX_RETRIES", "3"))
REGULATOR_TURNAROUND_TARGET_DAYS = float(os.getenv("REGULATOR_TURNAROUND_TARGET_DAYS", "4.0"))
INTERNAL_COPILOT_TARGET_HOURS = float(os.getenv("INTERNAL_COPILOT_TARGET_HOURS", "2.0"))

# Ensure runtime directories exist
for _d in (DATA_DIR, UPLOAD_DIR, RENDER_DIR):
    _d.mkdir(parents=True, exist_ok=True)
