"""LexisNexis IDU REST v1: log in, create one report, wait for it to finish.

Everything here follows the provider's OpenAPI spec (docs/idu_rest_v1_openapi.yaml):

  * Login: POST {sso}/oauth/token  {"client_id", "client_secret"}
      -> {"token_type": "Bearer", "expires_in": 1800, "access_token"}.
    The token is cached per process until shortly before it expires.
  * Search: POST {idu}/reports with `Authorization: Bearer <token>` and the
    person (forename, middlename, surname, dob, address, reference), the
    checks (`actions`, or a saved `report_type_id`), `enduser_agreement`,
    and optionally `scorecard_id`, `test`, `config.full_er`
      -> 201 {"data": Report}.
  * A report still STARTED / PENDING is read again with GET {idu}/reports/{id}
    until COMPLETE or FAILED, for up to IDU_API_POLL_TIMEOUT seconds.

⚠️ A REPORT IS A PAID SEARCH. The POST is sent at most twice, and the second
time only after a 401 (the token was refused, so no report was made). Once a
report exists, every later error names its id, so it can be looked up in IDU
instead of being searched for again.

Only what the configured checks need is sent: name, date of birth, address and
reference. Emails and phone numbers are not -- they are used only by the
email / phone / OTP actions, which this search does not run.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from scrapers.idu.models import IDUConfig

from .client import IDUApiClient, IDUApiError, ProviderRequest
from .mapping import report_to_canonical

logger = logging.getLogger(__name__)

#: A token is renewed this many seconds before the provider says it expires.
TOKEN_MARGIN = 60
DONE = ("COMPLETE", "FAILED")


class _TokenCache:
    """Bearer tokens by (SSO URL, client id), shared by the threads of one process."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._tokens: dict = {}

    def get(self, key) -> Optional[str]:
        with self._lock:
            entry = self._tokens.get(key)
            if entry and entry[1] > self.clock():
                return entry[0]
            return None

    def put(self, key, token: str, expires_in: float) -> None:
        with self._lock:
            self._tokens[key] = (token, self.clock() + max(0.0, expires_in - TOKEN_MARGIN))

    def forget(self, key) -> None:
        with self._lock:
            self._tokens.pop(key, None)


TOKENS = _TokenCache()


def _address(query: IDUConfig) -> Optional[dict]:
    """The `address` object, or None when no address was given.

    The search form has house (number or name), street, town and postcode;
    the API wants address1-5 + postcode, address1 and postcode required. A
    house number goes on the street's line ("12 High Street"); a house name
    gets a line of its own ("Rose Cottage" / "High Street").
    """
    house = (query.house or "").strip()
    street = (query.street or "").strip()
    town = (query.town or "").strip()
    postcode = " ".join((query.postcode or "").upper().split())
    if not (house or street or town or postcode):
        return None
    if house and street and house[0].isdigit():
        lines = [f"{house} {street}", town]
    else:
        lines = [house, street, town]
    lines = [line for line in lines if line]
    address = {f"address{i}": line for i, line in enumerate(lines, start=1)}
    if postcode:
        address["postcode"] = postcode
    return address


def build_report_body(query: IDUConfig, config) -> dict:
    """The POST /reports body for one person (the spec's CreateReport)."""
    body: dict = {
        "forename": query.forename.strip(),
        "surname": query.surname.strip(),
        "enduser_agreement": bool(config.enduser_agreement),
    }
    if (query.middlename or "").strip():
        body["middlename"] = query.middlename.strip()
    if (query.yyyy or "").strip():
        body["dob"] = f"{int(query.yyyy):04d}-{int(query.mm):02d}-{int(query.dd):02d}"
    address = _address(query)
    if address:
        body["address"] = address
    if (query.reference or "").strip():
        body["reference"] = query.reference.strip()
    if config.report_type_id:
        body["report_type_id"] = config.report_type_id
    else:
        body["actions"] = list(config.actions)
    if config.scorecard_id:
        body["scorecard_id"] = config.scorecard_id
    if config.test_reports:
        body["test"] = True
    if config.full_er is not None:
        body["config"] = {"full_er": bool(config.full_er)}
    return body


def _report(answer: Any, what: str) -> dict:
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict):
        raise IDUApiError(f"IDU API answered the {what} without a report (`data`)", code="malformed")
    return data


class IDURestProvider:
    def __init__(self, tokens: _TokenCache = TOKENS, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.tokens = tokens
        self.clock = clock
        self.sleep = sleep

    # -- login -----------------------------------------------------------------
    def _token(self, config, client: IDUApiClient, fresh: bool = False) -> str:
        key = (config.sso_url, config.client_id)
        if fresh:
            self.tokens.forget(key)
        token = self.tokens.get(key)
        if token:
            client.add_secret(token)
            return token
        answer = client.send(ProviderRequest(
            method="POST", path=f"{config.sso_url}/oauth/token", what="login",
            json={"client_id": config.client_id, "client_secret": config.client_secret}))
        token = answer.get("access_token") if isinstance(answer, dict) else None
        if not isinstance(token, str) or not token:
            raise IDUApiError("IDU API login answered without an access_token", code="malformed")
        client.add_secret(token)
        expires_in = answer.get("expires_in")
        expires_in = float(expires_in) if isinstance(expires_in, (int, float)) else 0.0
        self.tokens.put(key, token, expires_in)
        logger.info("IDU API: logged in (%s), token valid %.0fs", config.env, expires_in)
        return token

    def _send(self, req: ProviderRequest, config, client: IDUApiClient) -> Any:
        """Send with a bearer token; after a 401 (token refused -- nothing was
        done), log in again and send once more."""
        req.headers = {"Authorization": f"Bearer {self._token(config, client)}",
                       "Accept": "application/json"}
        try:
            return client.send(req)
        except IDUApiError as exc:
            if exc.http_status != 401:
                raise
            logger.info("IDU API: token refused, logging in again")
            req.headers = {"Authorization": f"Bearer {self._token(config, client, fresh=True)}",
                           "Accept": "application/json"}
            return client.send(req)

    # -- one search ------------------------------------------------------------
    def run(self, query: IDUConfig, config, client: IDUApiClient) -> dict:
        """Create the report and return it as the canonical dict (mapping.py)."""
        report = _report(self._send(ProviderRequest(
            method="POST", path="reports", json=build_report_body(query, config), what="search"),
            config, client), "search")
        report_id = str(report.get("id") or "")
        logger.info("IDU API: report %s created, status %s", report_id or "(no id)",
                    report.get("status"))

        try:
            report = self._wait(report, report_id, config, client)
            status = report.get("status")
            if status == "FAILED":
                notes = "; ".join(_annotations(report)) or "no reason given"
                raise IDUApiError(f"IDU report {report_id} FAILED at the provider: {notes}. "
                                  f"Look it up in IDU before searching again",
                                  code="failed")
            if status != "COMPLETE":
                raise IDUApiError(f"IDU report {report_id} has an unknown status {status!r}",
                                  code="malformed")
            return report_to_canonical(report, requested=() if config.report_type_id
                                       else config.actions)
        except IDUApiError as exc:
            if report_id and report_id not in exc.message:
                exc.message = (f"{exc.message} (IDU report {report_id} was created: look it up "
                               f"in IDU rather than searching again)")
                exc.args = (exc.message,)
            raise

    def _wait(self, report: dict, report_id: str, config, client: IDUApiClient) -> dict:
        if report.get("status") in DONE:
            return report
        if not report_id:
            raise IDUApiError(f"IDU report is {report.get('status')!r} but has no id to check on",
                              code="malformed")
        deadline = self.clock() + config.poll_timeout
        while report.get("status") not in DONE:
            if self.clock() >= deadline:
                raise IDUApiError(f"IDU report {report_id} is still {report.get('status')} after "
                                  f"{config.poll_timeout:g}s; not repeated, as it may yet finish: "
                                  f"look it up in IDU rather than searching again",
                                  code="timeout")
            self.sleep(config.poll_interval)
            report = _report(self._send(ProviderRequest(
                method="GET", path=f"reports/{report_id}", what="report check"),
                config, client), "report check")
        return report


def _annotations(report: dict) -> list:
    notes = report.get("annotations") or []
    if not isinstance(notes, list):
        return [str(notes)]
    return [str(n.get("message") if isinstance(n, dict) else n) for n in notes
            if (n.get("message") if isinstance(n, dict) else n)]
