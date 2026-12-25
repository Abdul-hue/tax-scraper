"""Settings for the IDU API search (LexisNexis IDU REST v1), from backend/.env.

Source: the provider's OpenAPI spec, kept in docs/idu_rest_v1_openapi.yaml.

Required -- from the LexisNexis Web Services portal, "SSO Live API Client
Credentials" (NOT the "Live IDU API Settings" customer key / secret, which
are for the older SOAP API):

  IDU_API_CLIENT_ID         the "Client ID"
  IDU_API_CLIENT_SECRET     its client secret
  IDU_API_ENDUSER_AGREEMENT true or false -- sent with every search as
                            `enduser_agreement`: "confirmation that the
                            end-user has agreed for the identity check to be
                            performed. Declining the agreement will restrict
                            some actions and datasets." A compliance decision,
                            so there is no default.

Optional:

  IDU_API_ENV               production (default) or sandbox. Picks the login
                            (SSO) and IDU URLs below. Sandbox needs its own
                            credentials from LexisNexis: the portal shows live
                            ones only.
  IDU_API_SSO_URL           override the SSO URL (token at /oauth/token)
  IDU_API_URL               override the IDU URL (reports at /reports)
  IDU_API_ACTIONS           comma-separated report actions each search runs
                            (default DEFAULT_ACTIONS: the checks CAT reads).
                            ⚠️ Each is a paid dataset; one your account does
                            not have fails the search with error 1153.
  IDU_API_REPORT_TYPE_ID    run a report type saved in IDU instead of
                            IDU_API_ACTIONS (the API refuses both together)
  IDU_API_SCORECARD_ID      score the report with this scorecard (verdict =
                            PASS / REFER / FAIL)
  IDU_API_FULL_ER           true: query the full electoral register (needs the
                            permission, else error 1161). Unset: not sent.
  IDU_API_TEST_REPORTS      true: tag reports as "test" (kept out of the
                            provider's reporting; still a real, billed search)
  IDU_API_CONNECT_TIMEOUT   seconds to connect (default 10)
  IDU_API_READ_TIMEOUT      seconds to wait for an answer (default 60)
  IDU_API_POLL_TIMEOUT      seconds to wait for a report still STARTED /
                            PENDING to finish (default 30)
  IDU_API_MAX_ATTEMPTS      tries for a request the provider never ran: a
                            connection that could not be opened (default 3)
  IDU_API_MAX_RETRY_WAIT    the longest wait between those tries (default 30)

The secret is only ever read here and used by the client: it is never logged,
returned to a caller or sent to the frontend.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .client import IDUApiError

ENVIRONMENTS = {
    "production": ("https://sso.api.lexisnexisrisk.co.uk",
                   "https://idu.api.lexisnexisrisk.co.uk/v1"),
    "sandbox": ("https://sandbox.sso.api.lexisnexisrisk.co.uk",
                "https://sandbox.idu.api.lexisnexisrisk.co.uk/v1"),
}

#: The spec's "List of report actions" (Appendix).
KNOWN_ACTIONS = frozenset((
    "address-insights", "address-verification", "age-verification",
    "bank-account-validation", "bank-account-verification", "ccj-screening",
    "company-officer-screening", "credit-active", "death-screening",
    "dob-verification", "driving-licence-validation", "email-risk",
    "insolvency-screening", "lexid-match", "nfi-amberhill", "ni-number-validation",
    "otp-email", "otp-email-verification", "otp-sms", "otp-sms-verification",
    "passport-validation", "pep-screening", "phone-match", "phone-number-validation",
    "prs-verification", "remote-check", "sanction-screening",
))

#: One action per check CAT reads from an IDU search (platform/scrapers.py ::
#: run_idu): electoral roll / Tracesmart register / telephone directory / gone
#: away (address-verification), DOB, mortality, PEP, sanctions, insolvency,
#: CCJ, company director and credit active.
DEFAULT_ACTIONS = (
    "address-verification", "dob-verification", "death-screening",
    "pep-screening", "sanction-screening", "insolvency-screening",
    "ccj-screening", "company-officer-screening", "credit-active",
)

TRUE = ("true", "1", "yes", "on")
FALSE = ("false", "0", "no", "off")


@dataclass(frozen=True)
class IDUApiConfig:
    client_id: str
    client_secret: str = field(repr=False)   # never printed, even in a traceback's repr
    enduser_agreement: bool = False
    env: str = "production"
    sso_url: str = ENVIRONMENTS["production"][0]
    base_url: str = ENVIRONMENTS["production"][1]
    actions: tuple = DEFAULT_ACTIONS
    report_type_id: str = ""
    scorecard_id: str = ""
    full_er: "bool | None" = None
    test_reports: bool = False
    connect_timeout: float = 10.0
    read_timeout: float = 60.0
    poll_timeout: float = 30.0
    poll_interval: float = 2.0
    max_attempts: int = 3
    max_retry_wait: float = 30.0


def _misconfigured(message: str) -> IDUApiError:
    return IDUApiError(f"IDU API is misconfigured: {message}", code="not_configured")


def _number(name: str, default: float, minimum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = minimum - 1
    if value < minimum:
        raise _misconfigured(f"{name} must be a number of at least {minimum:g}")
    return value


def _flag(name: str):
    """True / False from the environment; None when unset."""
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return None
    if raw in TRUE:
        return True
    if raw in FALSE:
        return False
    raise _misconfigured(f"{name} must be true or false")


def _https(name: str, default: str) -> str:
    url = os.getenv(name, "").strip().rstrip("/") or default
    if not url.lower().startswith("https://"):
        raise _misconfigured(f"{name} must start with https://")
    return url


def load_config() -> IDUApiConfig:
    """The settings, or IDUApiError(code="not_configured") naming what is missing."""
    client_id = os.getenv("IDU_API_CLIENT_ID", "").strip()
    client_secret = os.getenv("IDU_API_CLIENT_SECRET", "").strip()
    agreement = _flag("IDU_API_ENDUSER_AGREEMENT")
    missing = [name for name, value in (("IDU_API_CLIENT_ID", client_id),
                                        ("IDU_API_CLIENT_SECRET", client_secret),
                                        ("IDU_API_ENDUSER_AGREEMENT", agreement)) if value in ("", None)]
    if missing:
        raise IDUApiError(f"IDU API is not set up on this server: add {', '.join(missing)} "
                          f"to backend/.env", code="not_configured")

    env = os.getenv("IDU_API_ENV", "").strip().lower() or "production"
    if env not in ENVIRONMENTS:
        raise _misconfigured(f"IDU_API_ENV must be one of {', '.join(ENVIRONMENTS)}")
    sso_default, idu_default = ENVIRONMENTS[env]

    report_type_id = os.getenv("IDU_API_REPORT_TYPE_ID", "").strip()
    raw_actions = os.getenv("IDU_API_ACTIONS", "").strip()
    if report_type_id and raw_actions:
        raise _misconfigured("set IDU_API_REPORT_TYPE_ID or IDU_API_ACTIONS, not both "
                             "(the API refuses both together)")
    actions: tuple = ()
    if not report_type_id:
        actions = tuple(a.strip().lower() for a in raw_actions.split(",") if a.strip()) \
            if raw_actions else DEFAULT_ACTIONS
        unknown = [a for a in actions if a not in KNOWN_ACTIONS]
        if unknown:
            raise _misconfigured(f"IDU_API_ACTIONS has unknown action(s): {', '.join(unknown)}")
        if len(set(actions)) != len(actions):
            raise _misconfigured("IDU_API_ACTIONS lists an action twice")
        if not actions:
            raise _misconfigured("IDU_API_ACTIONS is empty")

    return IDUApiConfig(
        client_id=client_id,
        client_secret=client_secret,
        enduser_agreement=agreement,
        env=env,
        sso_url=_https("IDU_API_SSO_URL", sso_default),
        base_url=_https("IDU_API_URL", idu_default),
        actions=actions,
        report_type_id=report_type_id,
        scorecard_id=os.getenv("IDU_API_SCORECARD_ID", "").strip(),
        full_er=_flag("IDU_API_FULL_ER"),
        test_reports=bool(_flag("IDU_API_TEST_REPORTS")),
        connect_timeout=_number("IDU_API_CONNECT_TIMEOUT", 10.0, 1),
        read_timeout=_number("IDU_API_READ_TIMEOUT", 60.0, 1),
        poll_timeout=_number("IDU_API_POLL_TIMEOUT", 30.0, 0),
        max_attempts=int(_number("IDU_API_MAX_ATTEMPTS", 3, 1)),
        max_retry_wait=_number("IDU_API_MAX_RETRY_WAIT", 30.0, 0),
    )
