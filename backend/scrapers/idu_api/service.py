"""One IDU search over the API (LexisNexis IDU REST v1): validate -> log in ->
create the report -> map it -> normalise.

`search()` always returns a dict -- the keys of `IDUResult.to_dict()` (what CAT
reads from the scraper today), plus:

  source  "idu_api" (the scraper's answers have no `source`)
  code    machine-readable outcome, so a caller never has to parse `error`:
            ok                the search ran; the result fields are filled in
            invalid           the search parameters cannot be sent (see `error`)
            not_configured    IDU_API_CLIENT_ID / _CLIENT_SECRET / _ENDUSER_AGREEMENT
                              missing, or another IDU_API_* setting wrong (config.py)
            incomplete        the report came back, but a data provider failed or a
                              check is missing: the fields are filled in, and `error`
                              says what cannot be relied on
            no_match          the report came back without any of the checks: IDU runs
                              them only when it can match the details to one person
            failed            the provider marked the report FAILED
            auth | rate_limited | rejected | server | timeout | transport | malformed
                              see client.py / provider.py / mapping.py / normalise.py
            unexpected        a bug in this code; logged with its traceback

Every outcome but "ok" sets `error`, which is how CAT recognises a failed search
(`platform/scrapers.py :: run_idu` checks `result.get("error")`).
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date
from typing import Optional

from scrapers.idu.models import IDUConfig, IDUResult

from .client import IDUApiClient, IDUApiError
from .config import IDUApiConfig, load_config
from .normalise import to_idu_result
from .provider import IDURestProvider

logger = logging.getLogger(__name__)

SOURCE = "idu_api"

UK_POSTCODE_RE = re.compile(r"^[A-Z]{1,2}[0-9][0-9A-Z]?\s*[0-9][A-Z]{2}$", re.IGNORECASE)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_CHARS_RE = re.compile(r"^[0-9+()\-.\s]+$")
#: The provider's limits (spec: PersonWithName, PersonAddress, Reference).
MAX_NAME = 64
MAX_LINE = 64
MAX_REFERENCE = 255
MAX_FIELD = 200


def _invalid(message: str) -> IDUApiError:
    return IDUApiError(message, code="invalid")


def validate(query: IDUConfig) -> None:
    """Raise IDUApiError(code="invalid") if the search cannot be sent as given.

    The provider's own field limits are checked here, before anything is sent;
    what depends on the account (e.g. which fields a check requires) is left
    to the provider, whose validation errors come back with code "rejected".
    """
    for name in ("forename", "surname"):
        value = (getattr(query, name) or "").strip()
        if not value:
            raise _invalid(f"{name} is required")
        if len(value) > MAX_NAME:
            raise _invalid(f"{name} is longer than {MAX_NAME} characters")
    if len((query.middlename or "").strip()) > MAX_NAME:
        raise _invalid(f"middlename is longer than {MAX_NAME} characters")

    parts = [(query.dd or "").strip(), (query.mm or "").strip(), (query.yyyy or "").strip()]
    if any(parts):
        if not all(p.isdigit() for p in parts):
            raise _invalid("date of birth needs a day, month and year in numbers (dd, mm, yyyy)")
        try:
            dob = date(int(parts[2]), int(parts[1]), int(parts[0]))
        except ValueError:
            raise _invalid(f"date of birth {parts[0]}/{parts[1]}/{parts[2]} is not a real date")
        if not (1900 <= dob.year and dob <= date.today()):
            raise _invalid(f"date of birth {dob.strftime('%d/%m/%Y')} is out of range")

    postcode = (query.postcode or "").strip()
    if postcode and not UK_POSTCODE_RE.match(postcode):
        raise _invalid(f"postcode '{postcode}' is not a UK postcode")

    for name in ("email", "email2"):
        value = (getattr(query, name) or "").strip()
        if value and not EMAIL_RE.match(value):
            raise _invalid(f"{name} '{value}' is not an email address")

    for name in ("mobile", "mobile2", "landline", "landline2"):
        value = (getattr(query, name) or "").strip()
        if value:
            digits = re.sub(r"\D", "", value)
            if not PHONE_CHARS_RE.match(value) or not 7 <= len(digits) <= 15:
                raise _invalid(f"{name} '{value}' is not a phone number")

    for name in ("house", "street", "town"):
        if len((getattr(query, name) or "").strip()) > MAX_LINE:
            raise _invalid(f"{name} is longer than {MAX_LINE} characters")
    if (query.house or "").strip()[:1].isdigit() and (query.street or "").strip():
        line = f"{query.house.strip()} {query.street.strip()}"
        if len(line) > MAX_LINE:
            raise _invalid(f"house and street together are longer than {MAX_LINE} characters")
    if len((query.reference or "").strip()) > MAX_REFERENCE:
        raise _invalid(f"reference is longer than {MAX_REFERENCE} characters")
    if len((query.gender or "").strip()) > MAX_FIELD:
        raise _invalid(f"gender is longer than {MAX_FIELD} characters")


def _answer(result: IDUResult, code: str) -> dict:
    out = result.to_dict()
    out["source"] = SOURCE
    out["code"] = code
    return out


def search(query: IDUConfig, *, config: Optional[IDUApiConfig] = None,
           provider: Optional[IDURestProvider] = None,
           client: Optional[IDUApiClient] = None) -> dict:
    """Run one IDU search over the API. Never raises: see the module docstring."""
    scraped_at = time.strftime("%Y-%m-%d %H:%M:%S")
    provider = provider or IDURestProvider()
    started = time.monotonic()
    try:
        validate(query)
        config = config or load_config()
        client = client or IDUApiClient(config)
        answer = provider.run(query, config, client)
        problems = answer.pop("problems", None) or []
        no_match = answer.pop("no_match", False)
        result = to_idu_result(answer, query, scraped_at)
        logger.info("IDU API search done in %.1fs: search_id=%s verdict=%s problems=%d",
                    time.monotonic() - started, result.search_id, result.verdict, len(problems))
        if problems:
            result.error = (f"IDU API search {result.search_id} is incomplete, so it cannot be "
                            f"relied on as clear: " + "; ".join(problems))
            logger.warning("%s", result.error)
            return _answer(result, "no_match" if no_match else "incomplete")
        return _answer(result, "ok")
    except IDUApiError as exc:
        logger.warning("IDU API search failed (%s): %s", exc.code, exc.message)
        return _answer(IDUResult(config=dict(query.__dict__), scraped_at=scraped_at,
                                 error=exc.message), exc.code)
    except Exception:
        logger.exception("IDU API search failed unexpectedly")
        return _answer(IDUResult(config=dict(query.__dict__), scraped_at=scraped_at,
                                 error="IDU API search failed unexpectedly; see the server log"),
                       "unexpected")
