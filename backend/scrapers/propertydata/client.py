"""
Thin client for the PropertyData API (https://propertydata.co.uk/api).

Plain HTTPS requests with an API key: no browser, so no Cloudflare/CAPTCHA.

  * Key: PROPERTYDATA_API_KEY in .env, sent in the X-API-Key header.
  * Credits: every successful call (and a 404 "no data"/"pick a property" answer)
    uses credits from the monthly allowance. Successful answers are cached on disk
    for PROPERTYDATA_CACHE_DAYS (default 7) so a repeat search is free. PropertyData's
    licence allows keeping data for at most 60 days, so the TTL is capped at 60.
  * Rate limits: on 429 (X14) / 503 (X20) the call waits for Retry-After and retries.
  * TLS: uses the operating system's certificate store (truststore) when installed.
    Antivirus HTTPS scanning (e.g. Avast on the dev laptop) re-signs traffic with its
    own root certificate, which Windows trusts but Python's bundled list does not.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import ssl
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import requests
from requests.adapters import HTTPAdapter

from ..common.atomic import atomic_write_json

logger = logging.getLogger(__name__)

BASE_URL = "https://api.propertydata.co.uk"
CACHE_DIR = Path(__file__).resolve().parents[2] / "output" / "propertydata" / "cache"
MAX_CACHE_DAYS = 60          # PropertyData licence: store data for up to 60 days
MAX_RETRY_WAIT = 60          # seconds; never block a request longer than this per retry
RETRY_CODES = {"X14", "X20"}  # rate limited / server busy


class PropertyDataError(Exception):
    """An error answer from PropertyData (or a missing key)."""

    def __init__(self, message: str, code: str = "", http_status: Optional[int] = None,
                 payload: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status
        self.payload = payload or {}


class _SystemTrustAdapter(HTTPAdapter):
    """Verify TLS against the OS certificate store instead of certifi's bundle."""

    def init_poolmanager(self, *args, **kwargs):
        import truststore
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return super().init_poolmanager(*args, **kwargs)


def _make_session() -> requests.Session:
    session = requests.Session()
    try:
        import truststore  # noqa: F401
        session.mount("https://", _SystemTrustAdapter())
    except ImportError:
        logger.info("truststore not installed: using requests' default certificates")
    return session


class PropertyDataClient:
    def __init__(self, api_key: Optional[str] = None, cache_days: Optional[float] = None,
                 cache_dir: Path = CACHE_DIR, session: Optional[requests.Session] = None,
                 timeout: int = 60, max_retries: int = 2):
        self.api_key = api_key if api_key is not None else os.getenv("PROPERTYDATA_API_KEY", "")
        if cache_days is None:
            cache_days = float(os.getenv("PROPERTYDATA_CACHE_DAYS", "7"))
        self.cache_seconds = max(0.0, min(cache_days, MAX_CACHE_DAYS)) * 86400
        self.cache_dir = Path(cache_dir)
        self.session = session or _make_session()
        self.timeout = timeout
        self.max_retries = max_retries

    # ── public ────────────────────────────────────────────────────────────────

    def get(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """
        GET an endpoint and return its JSON body (status == "success").
        The returned dict gets "_cached" (True when it came from the disk cache) and
        "_retrieved_at" (ISO time PropertyData actually answered, kept through the cache).
        Raises PropertyDataError for any error answer.
        """
        if not self.api_key:
            raise PropertyDataError("PROPERTYDATA_API_KEY is not set in .env", code="not_configured")

        params = {k: v for k, v in params.items() if v not in (None, "")}
        cache_file = self._cache_file(endpoint, params)
        cached = self._read_cache(cache_file)
        if cached is not None:
            cached["_cached"] = True
            cached.setdefault("_retrieved_at", datetime.fromtimestamp(
                cache_file.stat().st_mtime, timezone.utc).isoformat())
            return cached

        body = self._request(endpoint, params)
        body["_retrieved_at"] = datetime.now(timezone.utc).isoformat()
        self._write_cache(cache_file, body)
        body["_cached"] = False
        return body

    # ── HTTP ──────────────────────────────────────────────────────────────────

    def _request(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{BASE_URL}/{endpoint.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout,
                                        headers={"X-API-Key": self.api_key, "Accept": "application/json"})
            except requests.RequestException as e:
                raise PropertyDataError(f"Could not reach PropertyData: {e}", code="network") from e

            try:
                body = resp.json()
            except ValueError:
                raise PropertyDataError(
                    f"PropertyData returned a non-JSON answer (HTTP {resp.status_code})",
                    code="bad_response", http_status=resp.status_code,
                )

            if isinstance(body, dict) and body.get("status") == "success":
                return body

            body = body if isinstance(body, dict) else {}
            code = str(body.get("code") or "")
            message = body.get("message") or f"PropertyData error (HTTP {resp.status_code})"

            if (code in RETRY_CODES or resp.status_code in (429, 503)) and attempt < self.max_retries:
                wait = self._retry_after(resp)
                logger.warning("PropertyData %s (%s): retrying in %ss", endpoint, code or resp.status_code, wait)
                time.sleep(wait)
                continue

            raise PropertyDataError(message, code=code, http_status=resp.status_code, payload=body)

        raise PropertyDataError("PropertyData retries exhausted", code="retries_exhausted")  # pragma: no cover

    @staticmethod
    def _retry_after(resp) -> float:
        try:
            return max(1.0, min(float(resp.headers.get("Retry-After", "")), MAX_RETRY_WAIT))
        except (TypeError, ValueError):
            return 5.0

    # ── cache ─────────────────────────────────────────────────────────────────

    def _cache_file(self, endpoint: str, params: Dict[str, Any]) -> Path:
        # The API key is never part of the cache key or the cached file.
        norm = {k: str(v).strip().upper() for k, v in sorted(params.items())}
        digest = hashlib.sha256(json.dumps([endpoint, norm]).encode()).hexdigest()[:32]
        return self.cache_dir / f"{endpoint.strip('/').replace('/', '_')}_{digest}.json"

    def _read_cache(self, path: Path) -> Optional[Dict[str, Any]]:
        if self.cache_seconds <= 0 or not path.exists():
            return None
        if time.time() - path.stat().st_mtime > self.cache_seconds:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write_cache(self, path: Path, body: Dict[str, Any]) -> None:
        if self.cache_seconds <= 0:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Unique temp name per process, thread and call (11b): the old
            # pid-only name was shared by two threads of one worker writing
            # the same key. Two writers of one key: the last complete one wins
            # (both hold the same provider answer for that key).
            atomic_write_json(path, body)
        except OSError as e:
            logger.warning("Could not cache PropertyData answer: %s", e)
