"""HTTPS transport for the IDU API: timeouts, error classification, safe retries.

The requests themselves (URL, bearer token, body) are built by `provider.py`;
this module sends them and turns every way they can fail into an
`IDUApiError` with a machine-readable `code`, carrying the provider's own
error text (`{"message": ...}` or `{"errors": [{"code", "description"}]}`):

  auth          401 / 403 -- the credentials or the token were refused
  rate_limited  429 still answered after IDU_API_MAX_ATTEMPTS, or a Retry-After
                longer than IDU_API_MAX_RETRY_WAIT
  rejected      any other 4xx -- the provider refused the request as sent
                (422: its validation errors, e.g. "1153: The X report
                action is not enabled for your user")
  server        5xx
  timeout       no connection, or no answer, within the configured time
  transport     the connection failed (DNS, refused, reset)
  malformed     a 2xx whose body is not what was expected (e.g. not JSON)

⚠️ RETRIES ONLY WHERE THE PROVIDER CANNOT HAVE RUN THE SEARCH. An IDU search
may be billed. A connection that never opened, and a 429, are retried; a 5xx,
a read timeout or a connection lost mid-answer are NOT -- the provider may
have run (and charged for) the search, so the caller sees the error instead
of a second, silent search. (The same care as `landregistry_bg`'s "never
re-order".)

⚠️ THE CLIENT SECRET AND THE BEARER TOKEN NEVER LEAVE THIS PROCESS: every
message an error carries, and everything logged here, has them masked
(`_redact`; a token is added to the mask with `add_secret`).
"""
from __future__ import annotations

import logging
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Callable, Optional

import requests
from requests.adapters import HTTPAdapter

if TYPE_CHECKING:  # pragma: no cover
    from .config import IDUApiConfig

logger = logging.getLogger(__name__)

#: How much of an error answer's body is kept in the message, for diagnosis.
BODY_SNIPPET = 200


class IDUApiError(Exception):
    """A search that could not be completed, with why (`message`) and a `code`."""

    def __init__(self, message: str, code: str, http_status: Optional[int] = None,
                 retry_after: Optional[float] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status
        self.retry_after = retry_after


@dataclass
class ProviderRequest:
    """One HTTP request to the provider, as `provider.py` builds it."""
    method: str = "GET"
    path: str = ""                     # appended to the IDU URL, or a full https:// URL
    headers: dict = field(default_factory=dict, repr=False)   # holds the bearer token
    params: Optional[dict] = None
    json: Any = None
    data: Any = None
    expect: str = "json"               # "json" -> parsed JSON; "text" -> str
    what: str = "request"              # for messages, e.g. "login", "search"


class _SystemTrustAdapter(HTTPAdapter):
    """Verify TLS against the OS certificate store (antivirus HTTPS scanning on
    the dev laptop re-signs traffic with a root only Windows trusts)."""

    def init_poolmanager(self, *args, **kwargs):
        import truststore
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return super().init_poolmanager(*args, **kwargs)


def _new_session() -> requests.Session:
    session = requests.Session()
    try:
        import truststore  # noqa: F401
        session.mount("https://", _SystemTrustAdapter())
    except ImportError:
        pass
    return session


def _never_reached(exc: requests.RequestException) -> bool:
    """True when the connection itself could not be opened, so the provider
    never saw the request and retrying cannot run the search twice."""
    if isinstance(exc, requests.ConnectTimeout):
        return True
    if not isinstance(exc, requests.ConnectionError):
        return False
    from urllib3.exceptions import MaxRetryError, NewConnectionError
    cause = exc.args[0] if exc.args else None
    if isinstance(cause, MaxRetryError):
        cause = cause.reason
    return isinstance(cause, NewConnectionError)


def _retry_after(value: Optional[str]) -> Optional[float]:
    """A Retry-After header (seconds, or an HTTP date) in seconds; None if absent or unreadable."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


class IDUApiClient:
    def __init__(self, config: "IDUApiConfig", session: Optional[requests.Session] = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.config = config
        self.session = session or _new_session()
        self.sleep = sleep
        self._secrets = {config.client_secret} - {""}

    def add_secret(self, value: str) -> None:
        """Mask `value` (e.g. a bearer token) wherever this client logs or reports."""
        if value:
            self._secrets.add(value)

    # -- helpers ---------------------------------------------------------------
    def _redact(self, text: Any) -> str:
        text = str(text)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def _url(self, path: str) -> str:
        if path.lower().startswith("https://"):
            return path
        base = self.config.base_url.rstrip("/")
        return f"{base}/{path.lstrip('/')}" if path else base

    def _snippet(self, resp) -> str:
        try:
            body = (resp.text or "").strip()
        except Exception:
            return ""
        return self._redact(" ".join(body.split())[:BODY_SNIPPET])

    def _provider_message(self, resp) -> str:
        """The provider's own error text: `message`, and/or each of `errors`
        (a list of {code, description}, or the token endpoint's
        {field: [message, ...]}); else the start of the body."""
        try:
            body = resp.json()
        except Exception:
            return repr(self._snippet(resp))
        if not isinstance(body, dict):
            return repr(self._snippet(resp))
        parts = []
        errors = body.get("errors")
        if isinstance(errors, list):
            for e in errors:
                if isinstance(e, dict):
                    code, text = e.get("code"), e.get("description") or e.get("message") or ""
                    parts.append(f"{code}: {text}" if code is not None else str(text))
                else:
                    parts.append(str(e))
        elif isinstance(errors, dict):
            for name, msgs in errors.items():
                msgs = msgs if isinstance(msgs, list) else [msgs]
                parts.extend(f"{name}: {m}" for m in msgs)
        message = body.get("message")
        if message and not parts:
            parts.append(str(message))
        text = "; ".join(p for p in parts if p) or repr(self._snippet(resp))
        return self._redact(text[:4 * BODY_SNIPPET])

    def _fail(self, message: str, code: str, **kw) -> IDUApiError:
        message = self._redact(message)
        logger.warning("IDU API: %s (%s)", message, code)
        return IDUApiError(message, code=code, **kw)

    # -- the request -----------------------------------------------------------
    def send(self, req: ProviderRequest) -> Any:
        """Send `req`; return the parsed body, or raise IDUApiError."""
        url = self._url(req.path)
        timeout = (self.config.connect_timeout, self.config.read_timeout)
        attempts = max(1, int(self.config.max_attempts))

        for attempt in range(1, attempts + 1):
            last = attempt == attempts
            started = time.monotonic()
            try:
                resp = self.session.request(
                    req.method, url, headers=req.headers, params=req.params,
                    json=req.json, data=req.data, timeout=timeout)
            except requests.RequestException as exc:
                if _never_reached(exc) and not last:
                    wait = min(2 ** (attempt - 1), self.config.max_retry_wait)
                    logger.info("IDU API: could not connect (attempt %d/%d), retrying in %.0fs: %s",
                                attempt, attempts, wait, self._redact(exc))
                    self.sleep(wait)
                    continue
                if isinstance(exc, requests.ConnectTimeout):
                    raise self._fail(f"IDU API could not be reached within "
                                     f"{self.config.connect_timeout:g}s", "timeout")
                if isinstance(exc, requests.Timeout):
                    raise self._fail(f"IDU API did not answer within {self.config.read_timeout:g}s. "
                                     f"The search may still have run at the provider, so it was "
                                     f"not repeated", "timeout")
                if isinstance(exc, requests.ConnectionError):
                    raise self._fail(f"IDU API connection failed: {exc}", "transport")
                raise self._fail(f"IDU API request failed: {exc}", "transport")

            status = resp.status_code
            logger.info("IDU API: HTTP %s in %.1fs (attempt %d/%d)",
                        status, time.monotonic() - started, attempt, attempts)

            if 200 <= status < 300:
                if req.expect == "text":
                    return resp.text
                try:
                    return resp.json()
                except ValueError:
                    raise self._fail(f"IDU API answered the {req.what} with HTTP {status} but not JSON: "
                                     f"{self._snippet(resp)!r}", "malformed", http_status=status)

            if status == 401:
                raise self._fail(f"IDU API refused the {req.what} (HTTP 401: "
                                 f"{self._provider_message(resp)}): check IDU_API_CLIENT_ID / "
                                 f"IDU_API_CLIENT_SECRET in backend/.env", "auth", http_status=status)
            if status == 403:
                raise self._fail(f"IDU API forbade the {req.what} (HTTP 403: "
                                 f"{self._provider_message(resp)}): this account may not be "
                                 f"allowed to do it", "auth", http_status=status)

            if status == 429:
                wait = _retry_after(resp.headers.get("Retry-After"))
                if wait is None:
                    wait = min(2 ** attempt, self.config.max_retry_wait)
                if not last and wait <= self.config.max_retry_wait:
                    logger.info("IDU API: rate limited (attempt %d/%d), waiting %.0fs",
                                attempt, attempts, wait)
                    self.sleep(wait)
                    continue
                raise self._fail("IDU API rate limit reached: try again "
                                 + (f"in {int(wait)}s" if wait else "shortly"),
                                 "rate_limited", http_status=status, retry_after=wait)

            if status >= 500:
                raise self._fail(f"IDU API server error on the {req.what} (HTTP {status}: "
                                 f"{self._provider_message(resp)}); not repeated, as the "
                                 f"search may have run", "server", http_status=status)

            raise self._fail(f"IDU API rejected the {req.what} (HTTP {status}): "
                             f"{self._provider_message(resp)}", "rejected", http_status=status)

        # Only reachable with max_attempts < 1, which __init__'s max(1, ...) prevents.
        raise self._fail("IDU API request was not sent", "transport")  # pragma: no cover
