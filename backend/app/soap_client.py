"""SOAP 1.1 core adapter for Starr Health legacy core system (M6).

Handles:
  - Session lifecycle (Login, proactive refresh before 5m / 25-call limit, re-login on SESSION_EXPIRED)
  - Retries with exponential backoff on SYSTEM_BUSY or transient HTTP errors
  - Idempotent SubmitClaimDecision via deterministic RequestId
  - GetClaimStatus reconciliation
  - Persistent policy caching so evals avoid redundant 2-6s round-trips
"""

from __future__ import annotations

import json
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Optional
from xml.sax.saxutils import escape

import httpx

from .config import (
    POLICY_CACHE_PATH,
    SOAP_ENDPOINT,
    SOAP_MAX_RETRIES,
    SOAP_NAMESPACE,
    SOAP_PASSWORD,
    SOAP_SESSION_MAX_CALLS,
    SOAP_SESSION_TTL_SEC,
    SOAP_TIMEOUT_SEC,
    SOAP_USERNAME,
)


class SoapFaultError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(f"SOAP Fault [{code}]: {message}")
        self.code = code
        self.message = message


class StarrSoapClient:
    """Thread-safe SOAP 1.1 client with automatic session refresh, retries, and idempotency."""

    def __init__(
        self,
        endpoint: str = SOAP_ENDPOINT,
        namespace: str = SOAP_NAMESPACE,
        username: str = SOAP_USERNAME,
        password: str = SOAP_PASSWORD,
        cache_path: Path = POLICY_CACHE_PATH,
    ):
        self.endpoint = endpoint
        self.namespace = namespace
        self.username = username
        self.password = password
        self.cache_path = cache_path
        self._lock = threading.Lock()
        self._token: Optional[str] = None
        self._token_created_at: float = 0.0
        self._calls_on_token: int = 0
        self._policy_cache: Dict[str, Dict[str, Any]] = self._load_cache()
        self.stats: Dict[str, Any] = {
            "total_calls": 0,
            "logins": 0,
            "retries": 0,
            "session_refreshes": 0,
            "last_latency_ms": None,
            "last_status": "unknown",
        }

    def _load_cache(self) -> Dict[str, Dict[str, Any]]:
        if self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self._policy_cache, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _build_envelope(self, body_xml: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns:v1="{self.namespace}">'
            f"<soapenv:Body>{body_xml}</soapenv:Body>"
            "</soapenv:Envelope>"
        )

    def _post_soap(self, action: str, body_xml: str) -> ET.Element:
        envelope = self._build_envelope(body_xml)
        headers = {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f'"{self.namespace}/{action}"',
        }
        last_err: Optional[Exception] = None
        for attempt in range(1, SOAP_MAX_RETRIES + 1):
            t0 = time.perf_counter()
            try:
                with httpx.Client(timeout=SOAP_TIMEOUT_SEC) as client:
                    resp = client.post(self.endpoint, content=envelope.encode("utf-8"), headers=headers)
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                self.stats["total_calls"] += 1
                self.stats["last_latency_ms"] = latency_ms
                self.stats["last_status"] = f"HTTP {resp.status_code}"

                root = None
                try:
                    root = ET.fromstring(resp.text)
                except ET.ParseError:
                    if resp.status_code >= 500:
                        raise RuntimeError(f"SOAP HTTP {resp.status_code}: {resp.text[:200]}")
                    raise

                fault = self._parse_fault(root)
                if fault:
                    code, msg = fault
                    combined_low = f"{code} {msg}".lower()
                    if "system_busy" in combined_low or "busy" in combined_low or "retry later" in combined_low:
                        if attempt < SOAP_MAX_RETRIES:
                            self.stats["retries"] += 1
                            time.sleep(0.8 * (2 ** (attempt - 1)))
                            continue
                    raise SoapFaultError(code, msg)

                if resp.status_code >= 500:
                    raise RuntimeError(f"SOAP HTTP {resp.status_code}: {resp.text[:200]}")
                return root
            except SoapFaultError:
                raise
            except (httpx.RequestError, ET.ParseError, RuntimeError) as exc:
                last_err = exc
                if attempt < SOAP_MAX_RETRIES:
                    self.stats["retries"] += 1
                    time.sleep(0.8 * (2 ** (attempt - 1)))
                    continue
                raise RuntimeError(f"SOAP {action} failed after {SOAP_MAX_RETRIES} attempts: {last_err}") from exc
        raise RuntimeError(f"SOAP {action} exhausted retries: {last_err}")

    @staticmethod
    def _parse_fault(root: ET.Element) -> Optional[tuple[str, str]]:
        fault_code = ""
        fault_string = ""
        has_fault = False
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "Fault":
                has_fault = True
            elif has_fault and tag in ("faultcode", "Code", "Value") and not fault_code:
                fault_code = (elem.text or "").strip()
            elif has_fault and tag in ("faultstring", "Reason", "Text", "detail") and not fault_string:
                fault_string = (elem.text or "").strip()
        if has_fault:
            return (fault_code or "SOAP_FAULT", fault_string or "Unknown SOAP fault")
        return None

    @staticmethod
    def _extract_fields(root: ET.Element) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if elem.text and elem.text.strip():
                out[tag] = elem.text.strip()
        return out

    def _ensure_session_locked(self, force_refresh: bool = False) -> str:
        now = time.time()
        expired = (
            not self._token
            or force_refresh
            or (now - self._token_created_at) >= SOAP_SESSION_TTL_SEC
            or self._calls_on_token >= SOAP_SESSION_MAX_CALLS
        )
        if expired:
            if self._token:
                self.stats["session_refreshes"] += 1
            body = (
                f"<v1:Login><Username>{escape(self.username)}</Username>"
                f"<Password>{escape(self.password)}</Password></v1:Login>"
            )
            root = self._post_soap("Login", body)
            fields = self._extract_fields(root)
            token = fields.get("SessionToken")
            if not token:
                raise RuntimeError("SOAP Login did not return SessionToken")
            self._token = token
            self._token_created_at = now
            self._calls_on_token = 0
            self.stats["logins"] += 1
        return self._token  # type: ignore[return-value]

    def _call_with_session(self, action: str, body_builder) -> Dict[str, str]:
        for reauth in range(2):
            with self._lock:
                token = self._ensure_session_locked(force_refresh=(reauth > 0))
                self._calls_on_token += 1
            try:
                root = self._post_soap(action, body_builder(token))
                return self._extract_fields(root)
            except SoapFaultError as exc:
                if reauth == 0 and ("SESSION_EXPIRED" in exc.code or "SESSION_EXPIRED" in exc.message):
                    self.stats["session_refreshes"] += 1
                    continue
                raise
        raise RuntimeError(f"SOAP {action} failed after session refresh")

    def get_policy(self, policy_number: str, use_cache: bool = True) -> Dict[str, Any]:
        pno = (policy_number or "").strip()
        if not pno:
            raise ValueError("Policy number is required")
        if use_cache and pno in self._policy_cache:
            rec = dict(self._policy_cache[pno])
            rec["_cached"] = True
            return rec

        fields = self._call_with_session(
            "GetPolicy",
            lambda tok: (
                f"<v1:GetPolicy><SessionToken>{escape(tok)}</SessionToken>"
                f"<PolicyNumber>{escape(pno)}</PolicyNumber></v1:GetPolicy>"
            ),
        )
        policy = {
            "PolicyNumber": fields.get("PolicyNumber", pno),
            "Plan": fields.get("Plan", "Starr Smart Health"),
            "MemberName": fields.get("MemberName", ""),
            "Age": int(fields["Age"]) if fields.get("Age", "").isdigit() else fields.get("Age"),
            "Gender": fields.get("Gender", ""),
            "DateOfBirth": fields.get("DateOfBirth", ""),
            "SumInsured": int(float(fields["SumInsured"])) if fields.get("SumInsured") else 500000,
            "FirstPolicyStartDate": fields.get("FirstPolicyStartDate", ""),
            "_cached": False,
        }
        with self._lock:
            self._policy_cache[pno] = {k: v for k, v in policy.items() if not k.startswith("_")}
            self._save_cache()
        return policy

    def submit_claim_decision(
        self,
        *,
        claim_id: str,
        decision: str,
        payable_amount: int,
        remarks: str,
        request_id: str,
    ) -> Dict[str, Any]:
        norm_decision = decision.strip().upper()
        if norm_decision not in ("APPROVE", "PARTIAL", "REJECT", "QUERY"):
            raise ValueError(f"Unsupported SOAP decision: {decision}")
        t0 = time.perf_counter()
        fields = self._call_with_session(
            "SubmitClaimDecision",
            lambda tok: (
                "<v1:SubmitClaimDecision>"
                f"<SessionToken>{escape(tok)}</SessionToken>"
                f"<ClaimId>{escape(claim_id)}</ClaimId>"
                f"<Decision>{escape(norm_decision)}</Decision>"
                f"<PayableAmount>{int(payable_amount)}</PayableAmount>"
                f"<Remarks>{escape(remarks[:500])}</Remarks>"
                f"<RequestId>{escape(request_id)}</RequestId>"
                "</v1:SubmitClaimDecision>"
            ),
        )
        return {
            "reference_number": fields.get("ReferenceNumber", ""),
            "status": fields.get("Status", "SUBMITTED"),
            "request_id": request_id,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "raw": fields,
        }

    def get_claim_status(self, claim_id: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        fields = self._call_with_session(
            "GetClaimStatus",
            lambda tok: (
                f"<v1:GetClaimStatus><SessionToken>{escape(tok)}</SessionToken>"
                f"<ClaimId>{escape(claim_id)}</ClaimId></v1:GetClaimStatus>"
            ),
        )
        return {
            "status": fields.get("Status", "UNKNOWN"),
            "reference_number": fields.get("ReferenceNumber", ""),
            "payable_amount": fields.get("PayableAmount", ""),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "raw": fields,
        }

    def health_summary(self) -> Dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "has_active_session": bool(self._token),
            "calls_on_current_session": self._calls_on_token,
            "session_ttl_sec": SOAP_SESSION_TTL_SEC,
            "cached_policies": len(self._policy_cache),
            **self.stats,
        }


soap_client = StarrSoapClient()
