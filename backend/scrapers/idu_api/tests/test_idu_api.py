"""
IDU API search (scrapers/idu_api, LexisNexis IDU REST v1) and the method
switch on /scrapers/idu.

No network, no browser, no provider account: the HTTP session is a fake that
answers with responses shaped as the provider's OpenAPI spec defines them
(docs/idu_rest_v1_openapi.yaml). The people and results are made up.

Run from backend/:
    python -m pytest scrapers/idu_api/tests -q
"""
from __future__ import annotations

import asyncio
import copy
import logging
import sys
from pathlib import Path

import pytest
import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu.models import IDUConfig, IDUResult                     # noqa: E402
from scrapers.idu_api import service as api_service                      # noqa: E402
from scrapers.idu_api.client import IDUApiClient, IDUApiError, ProviderRequest  # noqa: E402
from scrapers.idu_api.config import DEFAULT_ACTIONS, IDUApiConfig, load_config  # noqa: E402
from scrapers.idu_api.mapping import report_to_canonical                 # noqa: E402
from scrapers.idu_api.normalise import to_idu_result                     # noqa: E402
from scrapers.idu_api.provider import IDURestProvider, _TokenCache, build_report_body  # noqa: E402

SECRET = "cs-SECRET-0123456789abcdef"
TOKEN = "tok-SECRET-eyJhbGciOiJSUzI1NiJ9"
SSO = "https://sso.api.lexisnexisrisk.co.uk"
IDU = "https://idu.api.lexisnexisrisk.co.uk/v1"
REPORT_ID = "9a1b2c3d-0000-4000-8000-123456789abc"


# ── fakes ─────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status=200, body=None, text=None, headers=None):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else ("" if body is None else str(body))
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class _Session:
    """Answers each request with the next item: a _Resp, or an exception to raise."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _token(expires_in=1800):
    return _Resp(200, {"token_type": "Bearer", "expires_in": expires_in, "access_token": TOKEN})


#: A clean COMPLETE report for the default checks, as the spec's `Report` defines it.
CLEAN = {
    "id": REPORT_ID,
    "created_at": "2026-12-23T10:00:00Z",
    "updated_at": "2026-12-23T10:00:02Z",
    "status": "COMPLETE",
    "user": {"id": "00000000-0000-4000-8000-000000000001", "username": "api-user"},
    "context": {"reference": "TEST_123", "enduser_agreement": True},
    "annotations": [],
    "assessment": {"scorecard_id": None, "score": None, "result": None, "reasons": []},
    "attributes": {
        "address_current_er": True, "address_historic_er": True,
        "address_tracesmart_register": True, "address_telephone_directory": False,
        "address_gone_away_high": False, "address_gone_away_very_high": False,
        "address_verified": True, "ccj": False, "company_officer_current": False,
        "company_officer_historic": False, "credit_lenders": 3, "death_ddri": False,
        "death_gro": False, "death_halo": False, "dob_count": 2, "insolvency": False,
        "pep": False, "sanction": False,
    },
    "address_verification": {
        "verified": True, "address_found": True, "gone_away": False,
        "date_first_seen": 2015, "date_last_seen": 2026,
        "address": {"id": None, "address1": "12 Denshaw Drive", "address2": "Morley",
                    "postcode": "LS27 8RR"},
        "telephones": [],
        "sources": [{"source": "ER", "description": "Electoral Register", "recency": "2026-01-01"}],
    },
    "dob_verification": {"matched": True, "sources": [
        {"source": "ER", "recency": "2026-01-01", "dob_count": 2, "matched_dob": "1992-06-15"}]},
    "death_screening": {"matched": False, "sources": []},
    "pep_screening": {"matched": False, "sources": []},
    "sanction_screening": {"matched": False, "sources": []},
    "insolvency_screening": {"matched": False, "sources": []},
    "ccj_screening": {"matched": False, "amount_total": "0.00", "amount_currency": "GBP",
                      "sources": []},
    "company_officer_screening": {"matched": False, "active_appointment_count": 0,
                                  "resigned_appointment_count": 0, "sources": []},
    "credit_active": {"matched": True, "sources": [
        {"source": "CAIS", "recency": "2026-11-01", "accounts": 4, "lenders": 3}]},
}


def _hits():
    """CLEAN, but with a hit on every alert check."""
    r = copy.deepcopy(CLEAN)
    r["attributes"].update(pep=True, sanction=True, insolvency=True, ccj=True, death_gro=True,
                           company_officer_current=True, address_gone_away_high=True)
    r["address_verification"]["gone_away"] = True
    r["pep_screening"] = {"matched": True, "sources": [{
        "source": "WorldCompliance", "date_listed": "2019-01-01", "date_updated": "2024-05-01",
        "reason": "Member of Parliament", "level": "National",
        "categories": [{"name": "PEP"}], "entity_score": 96, "entity_id": "E1",
        "forename": "Michael", "surname": "Smith", "dob": "1992-06-15",
        "countries": [{"name": "United Kingdom"}], "aliases": [{"name": "Mike Smith"}]}]}
    r["sanction_screening"] = {"matched": True, "sources": [{
        "source": "HM Treasury", "date_listed": "2020-02-02", "date_updated": None,
        "reason": "Asset freeze", "categories": [{"name": "Sanction"}], "entity_score": 88,
        "entity_id": "E2", "forename": "Michael", "surname": "Smith", "dob": None,
        "countries": [], "aliases": []}]}
    r["insolvency_screening"] = {"matched": True, "sources": [{
        "source": "Individual Voluntary Arrangement (IVA)", "case_number": "IVA-123",
        "start_date": "2021-03-01", "end_date": None, "status": "Current",
        "forename": "Michael", "surname": "Smith"}]}
    r["ccj_screening"] = {"matched": True, "amount_total": "1500.00", "amount_currency": "GBP",
                          "sources": [{"source": "CCJ (England & Wales)", "case_number": "K1QZ1234",
                                       "court_name": "Leeds", "start_date": "2022-04-04",
                                       "revoked": False, "satisfied": False,
                                       "amount": "1500.00", "amount_currency": "GBP"}]}
    r["death_screening"] = {"matched": True, "sources": [
        {"source": "GRO", "date_of_death": "2025-01-01", "reference": "D1",
         "forename": "Michael", "surname": "Smith"}]}
    r["company_officer_screening"] = {"matched": True, "active_appointment_count": 1,
                                      "resigned_appointment_count": 0, "sources": [{
                                          "source": "Companies House", "status": "ACTIVE",
                                          "company_name": "SMITH TRADING LTD",
                                          "company_number": "01234567",
                                          "appointments": [{"role": "DIRECTOR",
                                                            "appointment_date": "2018-01-01",
                                                            "resigned": False}]}]}
    return r


def _created(report=None, status=201):
    return _Resp(status, {"data": CLEAN if report is None else report})


def _config(**kw):
    base = dict(client_id="client-1", client_secret=SECRET, enduser_agreement=True,
                sso_url=SSO, base_url=IDU, connect_timeout=5, read_timeout=20,
                poll_timeout=6, poll_interval=2, max_attempts=3, max_retry_wait=30)
    base.update(kw)
    return IDUApiConfig(**base)


def _query(**kw):
    base = dict(forename="Michael", middlename="Stephen", surname="Smith", dd="15", mm="06",
                yyyy="1992", gender="Male", postcode="ls27 8rr", street="Denshaw Drive",
                town="Morley", reference="TEST_123", email="m@example.invalid",
                mobile="07700900123")
    base.update(kw)
    return IDUConfig(**base)


def _search(*answers, query=None, provider=None, **cfg):
    """One search over a fake session. Returns (answer, session calls, sleeps)."""
    sleeps = []
    clock = _Clock()

    def sleep(s):
        sleeps.append(s)
        clock.now += s

    client = IDUApiClient(_config(**cfg), session=_Session(*answers), sleep=sleep)
    provider = provider or IDURestProvider(tokens=_TokenCache(clock), clock=clock, sleep=sleep)
    out = api_service.search(query or _query(), config=client.config, provider=provider,
                             client=client)
    return out, client.session.calls, sleeps


def _connect_refused():
    return requests.ConnectionError(MaxRetryError(None, "/", NewConnectionError(None, "refused")))


# ── configuration ─────────────────────────────────────────────────────────────

ENV_NAMES = ("IDU_API_CLIENT_ID", "IDU_API_CLIENT_SECRET", "IDU_API_ENDUSER_AGREEMENT",
             "IDU_API_ENV", "IDU_API_SSO_URL", "IDU_API_URL", "IDU_API_ACTIONS",
             "IDU_API_REPORT_TYPE_ID", "IDU_API_SCORECARD_ID", "IDU_API_FULL_ER",
             "IDU_API_TEST_REPORTS", "IDU_API_READ_TIMEOUT", "IDU_API_POLL_TIMEOUT")


@pytest.fixture
def env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    def set_(**values):
        for name, value in values.items():
            monkeypatch.setenv(name, value)
    set_(IDU_API_CLIENT_ID="client-1", IDU_API_CLIENT_SECRET=SECRET,
         IDU_API_ENDUSER_AGREEMENT="true")
    return set_


def test_missing_settings_are_named(env, monkeypatch):
    for name in ("IDU_API_CLIENT_ID", "IDU_API_CLIENT_SECRET", "IDU_API_ENDUSER_AGREEMENT"):
        monkeypatch.delenv(name)
    with pytest.raises(IDUApiError) as e:
        load_config()
    assert e.value.code == "not_configured"
    assert all(n in e.value.message for n in
               ("IDU_API_CLIENT_ID", "IDU_API_CLIENT_SECRET", "IDU_API_ENDUSER_AGREEMENT"))


def test_defaults_are_production_and_the_checks_cat_reads(env):
    cfg = load_config()
    assert (cfg.env, cfg.sso_url, cfg.base_url) == ("production", SSO, IDU)
    assert cfg.actions == DEFAULT_ACTIONS and cfg.enduser_agreement is True
    assert cfg.full_er is None and cfg.test_reports is False and cfg.report_type_id == ""
    assert SECRET not in repr(cfg)


def test_sandbox_environment(env):
    env(IDU_API_ENV="Sandbox")
    cfg = load_config()
    assert cfg.sso_url == "https://sandbox.sso.api.lexisnexisrisk.co.uk"
    assert cfg.base_url == "https://sandbox.idu.api.lexisnexisrisk.co.uk/v1"


def test_enduser_agreement_false_is_allowed(env):
    env(IDU_API_ENDUSER_AGREEMENT="false")
    assert load_config().enduser_agreement is False


def test_actions_and_options_from_env(env):
    env(IDU_API_ACTIONS="pep-screening, Sanction-Screening", IDU_API_SCORECARD_ID="sc-1",
        IDU_API_FULL_ER="yes", IDU_API_TEST_REPORTS="1", IDU_API_URL="https://x.example.invalid/v1/")
    cfg = load_config()
    assert cfg.actions == ("pep-screening", "sanction-screening")
    assert cfg.scorecard_id == "sc-1" and cfg.full_er is True and cfg.test_reports is True
    assert cfg.base_url == "https://x.example.invalid/v1"


@pytest.mark.parametrize("values, words", [
    (dict(IDU_API_ENV="live"), "IDU_API_ENV"),
    (dict(IDU_API_ENDUSER_AGREEMENT="maybe"), "IDU_API_ENDUSER_AGREEMENT"),
    (dict(IDU_API_ACTIONS="pep-screening,bogus-check"), "bogus-check"),
    (dict(IDU_API_ACTIONS="pep-screening,pep-screening"), "twice"),
    (dict(IDU_API_ACTIONS="pep-screening", IDU_API_REPORT_TYPE_ID="rt-1"), "not both"),
    (dict(IDU_API_URL="http://plain.example.invalid"), "https"),
    (dict(IDU_API_READ_TIMEOUT="soon"), "IDU_API_READ_TIMEOUT"),
])
def test_bad_settings(env, values, words):
    env(**values)
    with pytest.raises(IDUApiError) as e:
        load_config()
    assert e.value.code == "not_configured" and words in e.value.message
    assert SECRET not in e.value.message


def test_report_type_replaces_actions(env):
    env(IDU_API_REPORT_TYPE_ID="rt-1")
    cfg = load_config()
    assert cfg.report_type_id == "rt-1" and cfg.actions == ()


def test_unconfigured_server_answers_with_why_and_sends_nothing(env, monkeypatch):
    monkeypatch.delenv("IDU_API_CLIENT_SECRET")
    out = api_service.search(_query())
    assert out["code"] == "not_configured" and "IDU_API_CLIENT_SECRET" in out["error"]


# ── validation ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("change, words", [
    (dict(forename=" "), "forename is required"),
    (dict(surname=""), "surname is required"),
    (dict(dd="31", mm="02", yyyy="1990"), "not a real date"),
    (dict(dd="1", mm="", yyyy="1990"), "day, month and year"),
    (dict(dd="01", mm="01", yyyy="2999"), "out of range"),
    (dict(postcode="NOT A PC"), "not a UK postcode"),
    (dict(email="nobody"), "not an email address"),
    (dict(mobile="call me"), "not a phone number"),
    (dict(forename="x" * 65), "longer than 64"),
    (dict(street="x" * 65), "longer than 64"),
    (dict(house="1234", street="x" * 60), "together are longer than 64"),
    (dict(reference="x" * 256), "longer than 255"),
])
def test_invalid_search_is_refused_before_sending(change, words):
    out, calls, _ = _search(query=_query(**change))
    assert out["code"] == "invalid" and words in out["error"]
    assert calls == []


def test_valid_optional_fields_pass():
    api_service.validate(_query(postcode="ls278rr", email="a@b.co.uk", mobile="+44 (0)7700 900123",
                                dd="", mm="", yyyy=""))


# ── the request, as the spec defines it ───────────────────────────────────────

def test_report_body():
    body = build_report_body(_query(), _config())
    assert body == {
        "forename": "Michael", "middlename": "Stephen", "surname": "Smith",
        "dob": "1992-06-15",
        "address": {"address1": "Denshaw Drive", "address2": "Morley", "postcode": "LS27 8RR"},
        "reference": "TEST_123", "actions": list(DEFAULT_ACTIONS), "enduser_agreement": True,
    }   # no email / phone: no check in the search uses them


def test_report_body_house_number_and_name():
    assert build_report_body(_query(house="12"), _config())["address"]["address1"] == \
        "12 Denshaw Drive"
    address = build_report_body(_query(house="Rose Cottage"), _config())["address"]
    assert (address["address1"], address["address2"], address["address3"]) == \
        ("Rose Cottage", "Denshaw Drive", "Morley")


def test_report_body_options():
    body = build_report_body(_query(middlename="", dd="1", mm="2", yyyy="1980", reference=""),
                             _config(report_type_id="rt-1", actions=(), scorecard_id="sc-1",
                                     test_reports=True, full_er=False, enduser_agreement=False))
    assert body["report_type_id"] == "rt-1" and "actions" not in body
    assert body["scorecard_id"] == "sc-1" and body["test"] is True
    assert body["config"] == {"full_er": False} and body["enduser_agreement"] is False
    assert body["dob"] == "1980-02-01" and "middlename" not in body and "reference" not in body


def test_login_then_report():
    out, calls, _ = _search(_token(), _created())
    assert out["code"] == "ok" and out["error"] is None and out["source"] == "idu_api"
    (m1, u1, k1), (m2, u2, k2) = calls
    assert (m1, u1) == ("POST", f"{SSO}/oauth/token")
    assert k1["json"] == {"client_id": "client-1", "client_secret": SECRET}
    assert (m2, u2) == ("POST", f"{IDU}/reports")
    assert k2["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert k2["json"]["forename"] == "Michael" and k2["timeout"] == (5, 20)


def test_token_is_reused_until_it_expires():
    clock = _Clock()
    tokens = _TokenCache(clock)
    session = _Session(_token(1800), _created(), _created(), _token(1800), _created())
    client = IDUApiClient(_config(), session=session, sleep=lambda s: None)
    provider = IDURestProvider(tokens=tokens, clock=clock, sleep=lambda s: None)
    for advance in (0, 100, 1800):
        clock.now += advance
        assert api_service.search(_query(), config=client.config, provider=provider,
                                  client=client)["code"] == "ok"
    assert [u.rsplit("/", 1)[-1] for _, u, _ in session.calls] == \
        ["token", "reports", "reports", "token", "reports"]


def test_refused_token_logs_in_again_once():
    out, calls, _ = _search(_token(), _Resp(401, {"message": "Unauthenticated"}), _token(),
                            _created())
    assert out["code"] == "ok"
    assert [u.rsplit("/", 1)[-1] for _, u, _ in calls] == ["token", "reports", "token", "reports"]


def test_token_refused_twice_is_an_auth_error():
    out, calls, _ = _search(_token(), _Resp(401, {"message": "Unauthenticated"}), _token(),
                            _Resp(401, {"message": "Unauthenticated"}))
    assert out["code"] == "auth" and "IDU_API_CLIENT_ID" in out["error"]
    assert len(calls) == 4


def test_login_refused_sends_no_search():
    out, calls, _ = _search(_Resp(401, {"message": "Unauthenticated"}))
    assert out["code"] == "auth" and "login" in out["error"] and "Unauthenticated" in out["error"]
    assert len(calls) == 1


def test_login_without_token_is_malformed():
    out, calls, _ = _search(_Resp(200, {"token_type": "Bearer"}))
    assert out["code"] == "malformed" and len(calls) == 1


def test_forbidden_is_auth_with_the_providers_reason():
    out, _, _ = _search(_token(), _Resp(403, {"message": "Forbidden"}))
    assert out["code"] == "auth" and "403: Forbidden" in out["error"]


def test_validation_errors_carry_the_providers_codes():
    out, calls, _ = _search(_token(), _Resp(422, {"errors": [
        {"code": 1153, "description": "The credit-active report action is not enabled for your user"},
        {"code": 1246, "description": "The `dob` must represent an age of 18 or over"}]}))
    assert out["code"] == "rejected"
    assert "1153: The credit-active report action is not enabled" in out["error"]
    assert "1246:" in out["error"] and len(calls) == 2


@pytest.mark.parametrize("status", [500, 502, 503])
def test_server_error_is_not_repeated(status):
    out, calls, _ = _search(_token(), _Resp(status, {"message": "Service unavailable"}))
    assert out["code"] == "server" and "not repeated" in out["error"]
    assert "Service unavailable" in out["error"] and len(calls) == 2


def test_read_timeout_on_the_search_is_not_repeated():
    out, calls, _ = _search(_token(), requests.ReadTimeout("read timed out"))
    assert out["code"] == "timeout" and "not repeated" in out["error"] and len(calls) == 2


def test_connection_lost_mid_answer_is_not_repeated():
    out, calls, _ = _search(_token(), requests.ConnectionError("Connection reset by peer"))
    assert out["code"] == "transport" and len(calls) == 2


def test_connect_failure_is_retried():
    out, calls, sleeps = _search(_token(), _connect_refused(), _created())
    assert out["code"] == "ok" and len(calls) == 3 and sleeps == [1]


def test_connect_timeout_retried_then_reported():
    out, calls, _ = _search(_token(), *[requests.ConnectTimeout("connect timed out")] * 3)
    assert out["code"] == "timeout" and len(calls) == 4


def test_rate_limit_waits_retry_after_then_succeeds():
    out, calls, sleeps = _search(_token(), _Resp(429, headers={"Retry-After": "7"}), _created())
    assert out["code"] == "ok" and sleeps == [7.0] and len(calls) == 3


def test_non_json_answer_is_malformed():
    out, _, _ = _search(_token(), _Resp(201, body=None, text="<html>maintenance</html>"))
    assert out["code"] == "malformed" and "not JSON" in out["error"]


def test_answer_without_report_is_malformed():
    out, _, _ = _search(_token(), _Resp(201, {"message": "ok"}))
    assert out["code"] == "malformed" and "`data`" in out["error"]


# ── reports that are not finished, or failed ──────────────────────────────────

def test_pending_report_is_checked_until_complete():
    pending = dict(copy.deepcopy(CLEAN), status="PENDING")
    out, calls, sleeps = _search(_token(), _created(pending), _Resp(200, {"data": CLEAN}))
    assert out["code"] == "ok" and sleeps == [2]
    assert (calls[2][0], calls[2][1]) == ("GET", f"{IDU}/reports/{REPORT_ID}")
    assert calls[2][2]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_report_that_never_finishes_is_not_searched_again():
    pending = dict(copy.deepcopy(CLEAN), status="STARTED")
    out, calls, _ = _search(_token(), _created(pending), *[_Resp(200, {"data": pending})] * 3)
    assert out["code"] == "timeout" and REPORT_ID in out["error"]
    assert "look it up in IDU" in out["error"]
    assert [m for m, _, _ in calls].count("POST") == 2    # the login and ONE search


def test_failed_report():
    failed = dict(copy.deepcopy(CLEAN), status="FAILED",
                  annotations=[{"message": "Electoral roll provider unavailable"}])
    out, _, _ = _search(_token(), _created(failed))
    assert out["code"] == "failed" and REPORT_ID in out["error"]
    assert "Electoral roll provider unavailable" in out["error"]


def test_error_after_the_report_exists_names_it():
    pending = dict(copy.deepcopy(CLEAN), status="PENDING")
    out, _, _ = _search(_token(), _created(pending), _Resp(500, {"message": "boom"}))
    assert out["code"] == "server" and REPORT_ID in out["error"]


def test_data_provider_failure_is_incomplete_not_clear():
    partial = dict(copy.deepcopy(CLEAN), annotations=[{"message": "CCJ provider failed"}])
    out, _, _ = _search(_token(), _created(partial))
    assert out["code"] == "incomplete" and "CCJ provider failed" in out["error"]
    assert out["search_id"] == REPORT_ID and out["summary_items"]     # what came back is shown
    assert _cat_reads(out)["status"] == "error"


def test_requested_check_missing_from_report_is_incomplete():
    partial = copy.deepcopy(CLEAN)
    del partial["insolvency_screening"]
    out, _, _ = _search(_token(), _created(partial))
    assert out["code"] == "incomplete" and "insolvency-screening" in out["error"]


def test_report_type_does_not_expect_particular_checks():
    partial = copy.deepcopy(CLEAN)
    del partial["insolvency_screening"]
    out, _, _ = _search(_token(), _created(partial), report_type_id="rt-1", actions=())
    assert out["code"] == "ok"
    assert not any(i["label"] == "Insolvency" for i in out["summary_items"])


# ── secrets never leave ───────────────────────────────────────────────────────

def test_secret_and_token_are_masked_in_errors_and_logs(caplog):
    caplog.set_level(logging.DEBUG)
    out, _, _ = _search(_token(), _Resp(400, {"message": f"bad token {TOKEN} for {SECRET}"}))
    assert TOKEN not in out["error"] and SECRET not in out["error"] and "***" in out["error"]
    out, _, _ = _search(_Resp(422, text=f"client_secret={SECRET}"))
    assert SECRET not in out["error"]
    out, _, _ = _search(_token(), requests.ConnectionError(f"https://x/?t={TOKEN} reset"))
    assert TOKEN not in out["error"]
    assert TOKEN not in caplog.text and SECRET not in caplog.text


def test_secret_not_in_request_repr():
    req = ProviderRequest(method="POST", path="reports",
                          headers={"Authorization": f"Bearer {TOKEN}"})
    assert TOKEN not in repr(req)


# ── reading the report ────────────────────────────────────────────────────────

def _status(out):
    return {i["label"]: i["status"] for i in out["summary_items"]}


def test_clean_report():
    out, _, _ = _search(_token(), _created())
    assert out["search_id"] == REPORT_ID and out["date_of_search"] == "2026-12-23T10:00:00Z"
    assert out["verdict"] == "" and out["score"] == ""          # no scorecard
    assert _status(out) == {
        "Address Verified": "pass", "Electoral Roll": "pass", "Tracesmart Register": "pass",
        "Telephone Directory": "alert", "Gone Away": "pass", "DOB Verification": "pass",
        "Credit Active": "pass", "Mortality": "pass", "PEP & Sanctions": "pass",
        "CCJ": "pass", "Insolvency": "pass", "Company Director": "pass",
    }
    assert out["pep_entries"] == [] and out["sanction_result"] == "No matches found"
    assert out["ccj"] == {"CCJ": "No matches found"}
    assert out["insolvency"] == {"Insolvency": "No matches found"}
    assert out["company_director"] == {}
    assert out["address_detail"]["Address"] == "12 Denshaw Drive, Morley, LS27 8RR"
    assert out["pdf_url"] is None and out["screenshot_url"] is None


def test_report_with_hits():
    out, _, _ = _search(_token(), _created(_hits()))
    s = _status(out)
    assert s["Mortality"] == s["Gone Away"] == s["PEP & Sanctions"] == "alert"
    assert s["CCJ"] == s["Insolvency"] == s["Company Director"] == "alert"
    pep, sanction = out["pep_entries"]
    assert (pep["list_type"], pep["name"], pep["match_score"]) == ("pep", "Michael Smith", "96")
    assert pep["aliases"] == ["Mike Smith"] and pep["country"] == "United Kingdom"
    assert pep["position"] == "PEP (National)" and pep["last_updated"] == "2024-05-01"
    assert sanction["list_type"] == "sanction" and sanction["last_updated"] == "2020-02-02"
    assert out["sanction_result"] == "1 match(es): Michael Smith (Asset freeze)"
    assert "IVA-123" in out["insolvency"]["Records"][0]
    assert "K1QZ1234" in out["ccj"]["Judgments"][0] and out["ccj"]["Total"] == "GBP 1500.00"
    assert "SMITH TRADING LTD" in out["company_director"]["Companies"][0]
    assert "2025-01-01" in out["mortality"]["Death Records"][0]


def test_scorecard_assessment():
    r = dict(copy.deepcopy(CLEAN), assessment={"scorecard_id": "sc-1", "score": 85,
                                               "result": "REFER", "reasons": []})
    out, _, _ = _search(_token(), _created(r))
    assert (out["verdict"], out["score"]) == ("REFER", "85")


def test_one_list_screened_clean_is_not_a_pass():
    r = copy.deepcopy(CLEAN)
    del r["sanction_screening"]
    canonical = report_to_canonical(r)
    assert {i["label"]: i["status"] for i in canonical["summary_items"]}["PEP & Sanctions"] == \
        "not_checked"
    assert "sanction_result" not in canonical


@pytest.mark.parametrize("section", ["ccj_screening", "insolvency_screening", "pep_screening",
                                     "death_screening", "dob_verification"])
def test_screening_without_matched_is_malformed_not_clear(section):
    r = copy.deepcopy(CLEAN)
    del r[section]["matched"]
    out, _, _ = _search(_token(), _created(r))
    assert out["code"] == "malformed" and f"'{section}.matched'" in out["error"]


def test_attribute_hit_counts_even_if_section_says_no_match():
    r = copy.deepcopy(CLEAN)
    r["attributes"]["ccj"] = True
    assert {i["label"]: i["status"] for i in report_to_canonical(r)["summary_items"]}["CCJ"] == \
        "alert"


def test_only_one_label_contains_register():
    """CAT's tracesmart_register lookup falls back to the word "Register"."""
    labels = [i["label"] for i in report_to_canonical(_hits())["summary_items"]]
    assert [l for l in labels if "register" in l.lower()] == ["Tracesmart Register"]


# ── normalise: malformed / missing fields ─────────────────────────────────────

def _normalise(answer):
    return to_idu_result(answer, _query(), "2026-12-23 10:00:00")


def test_missing_fields_get_defaults():
    r = _normalise({"search_id": "1"})
    assert r.summary_items == [] and r.pep_entries == [] and r.insolvency == {}
    assert r.pdf_url is None and r.verdict == ""


@pytest.mark.parametrize("answer, field", [
    ({"search_id": "1", "pep_entries": "none"}, "pep_entries"),
    ({"search_id": "1", "pep_entries": ["x"]}, "pep_entries[0]"),
    ({"search_id": "1", "insolvency": ["IVA"]}, "insolvency"),
    ({"search_id": "1", "summary_items": [{"status": "pass"}]}, "summary_items[0]"),
    ({"search_id": "1", "summary_items": {"label": "x"}}, "summary_items"),
    ({"search_id": {"id": 1}}, "search_id"),
    ({"search_id": "1", "verdict": True}, "verdict"),
    ({"search_id": "1", "address_links": [1]}, "address_links[0]"),
])
def test_wrong_typed_field_fails_rather_than_disappearing(answer, field):
    with pytest.raises(IDUApiError) as e:
        _normalise(answer)
    assert e.value.code == "malformed" and f"'{field}'" in e.value.message


def test_report_with_no_id_and_no_data_is_not_a_result():
    out, _, _ = _search(_token(), _created({"status": "COMPLETE"}))
    assert out["code"] == "malformed" and "search reference" in out["error"]


def test_unexpected_exception_never_escapes():
    class _Broken(IDURestProvider):
        def run(self, query, config, client):
            raise KeyError("boom")
    out, _, _ = _search(provider=_Broken())
    assert out["code"] == "unexpected" and out["error"]


# ── CAT compatibility ─────────────────────────────────────────────────────────
# Mirrors what CAT's `platform/scrapers.py :: run_idu` does with the response
# (case-assessment-backend, read 2026-12-23): unwrap `result`, treat `status`
# error / `error` as a failure, treat no search_id + no data as a failure, then
# find each check by a word in its summary label (`check_status`).

def _cat_reads(raw: dict) -> dict:
    result = raw.get("result", raw)
    assert isinstance(result, dict)
    if raw.get("status") == "error" or result.get("error"):
        return {"status": "error", "error": result.get("error") or raw.get("error")}
    if result.get("search_id") is None and not any(result.get(k) for k in (
            "summary_items", "pep_entries", "ccj", "insolvency", "company_director",
            "address_detail")):
        return {"status": "error", "error": "no data"}
    assert isinstance(result.get("pep_entries", []), list)
    return {"status": "success", "search_id": result.get("search_id"),
            "pdf_url": result.get("pdf_url") or raw.get("pdf_url")}


def _cat_check_status(items, keywords, detail_dict=None, match_means="alert"):
    for item in items:
        if any(k.lower() in item.get("label", "").lower() for k in keywords):
            return item.get("status", "not_checked")
    if detail_dict and isinstance(detail_dict, dict):
        has_matches = found_negative = False
        for val in detail_dict.values():
            v = str(val[0] if isinstance(val, list) else val).lower()
            if "no matches found" in v or "not found" in v:
                found_negative = True
            elif v and v not in ("none", "nan", ""):
                has_matches = True
        if match_means == "alert_unmatched_grey":
            return "alert" if has_matches else "not_checked"
        if has_matches:
            return "alert"
        if found_negative:
            return "pass"
    return "not_checked"


def _cat_checks(out):
    s = out["summary_items"]
    return {
        "electoral_roll": _cat_check_status(s, ["Electoral Roll"]),
        "tracesmart_register": _cat_check_status(s, ["Tracesmart Register", "Register"]),
        "telephone_directory": _cat_check_status(s, ["Telephone Directory"]),
        "credit_active": _cat_check_status(s, ["Credit Active"]),
        "dob_verification": _cat_check_status(s, ["DOB Verification"]),
        "pep_sanction": "alert" if out["pep_entries"] else _cat_check_status(s, ["PEP", "Sanction"]),
        "mortality": _cat_check_status(s, ["Mortality"]),
        "gone_away": _cat_check_status(s, ["Gone Away"]),
        "ccj": _cat_check_status(s, ["CCJ"], out["ccj"]),
        "insolvency": _cat_check_status(s, ["Insolvency"], out["insolvency"]),
        "company_director": _cat_check_status([], ["Company Director", "Director"],
                                              out["company_director"],
                                              match_means="alert_unmatched_grey"),
    }


def test_api_response_has_every_key_the_scraper_response_has():
    scraper_keys = set(IDUResult(config={}, scraped_at="").to_dict())
    out, _, _ = _search(_token(), _created())
    assert scraper_keys <= set(out)
    assert set(out) - scraper_keys == {"source", "code"}


def test_cat_reads_a_clean_report():
    out, _, _ = _search(_token(), _created())
    assert _cat_reads(out) == {"status": "success", "search_id": REPORT_ID, "pdf_url": None}
    assert _cat_checks(out) == {
        "electoral_roll": "pass", "tracesmart_register": "pass", "telephone_directory": "alert",
        "credit_active": "pass", "dob_verification": "pass", "pep_sanction": "pass",
        "mortality": "pass", "gone_away": "pass", "ccj": "pass", "insolvency": "pass",
        "company_director": "not_checked",
    }


def test_cat_reads_every_hit():
    out, _, _ = _search(_token(), _created(_hits()))
    checks = _cat_checks(out)
    for name in ("pep_sanction", "mortality", "gone_away", "ccj", "insolvency", "company_director"):
        assert checks[name] == "alert", name


@pytest.mark.parametrize("answers", [
    (_Resp(401),), (_token(), _Resp(503)), (_token(), requests.ReadTimeout("t")),
    (_token(), _created({"status": "COMPLETE"})),
    (_token(), _created(dict(copy.deepcopy(CLEAN), status="FAILED"))),
])
def test_cat_reads_every_api_failure_as_failure(answers):
    out, _, _ = _search(*answers)
    assert _cat_reads(out)["status"] == "error"


# ── the method switch on /scrapers/idu ────────────────────────────────────────

from app.scrapers import service as app_service   # noqa: E402  (imports the scraper stack)
from app import urls                               # noqa: E402


@pytest.mark.parametrize("method, env_value, expected", [
    ("", None, "scraper"),            # CAT today: no method, no setting
    ("", "scraper", "scraper"),
    ("", "api", "api"),               # only when the server is switched on purpose
    ("", "API ", "api"),
    ("", "typo", "scraper"),          # a wrong setting never changes what CAT gets
    ("scraper", "api", "scraper"),    # an explicit method wins
    ("api", "scraper", "api"),
    (" Api ", None, "api"),
])
def test_resolve_idu_method(monkeypatch, method, env_value, expected):
    if env_value is None:
        monkeypatch.delenv("IDU_DEFAULT_METHOD", raising=False)
    else:
        monkeypatch.setenv("IDU_DEFAULT_METHOD", env_value)
    assert app_service.resolve_idu_method(method) == expected


def test_resolve_idu_method_refuses_unknown():
    with pytest.raises(ValueError):
        app_service.resolve_idu_method("gateway")


def _route(monkeypatch, env_value=None, **params):
    calls = []

    async def fake_scraper(**kw):
        calls.append(("scraper", kw))
        return {"search_id": "S", "error": None}

    async def fake_api(**kw):
        calls.append(("api", kw))
        return {"search_id": "A", "error": None, "source": "idu_api", "code": "ok"}

    monkeypatch.setattr(app_service, "run_idu_scraper", fake_scraper)
    monkeypatch.setattr(app_service, "run_idu_api_search", fake_api)
    if env_value is None:
        monkeypatch.delenv("IDU_DEFAULT_METHOD", raising=False)
    else:
        monkeypatch.setenv("IDU_DEFAULT_METHOD", env_value)
    base = dict(forename="Michael", surname="Smith", dd="15", mm="06", yyyy="1992",
                postcode="LS27 8RR")
    base.update(params)
    resp = asyncio.run(urls.get_idu(**base))
    return resp, calls


def test_route_cat_call_still_goes_to_the_scraper(monkeypatch):
    resp, calls = _route(monkeypatch)
    assert [c[0] for c in calls] == ["scraper"] and resp.status_code == 200
    assert calls[0][1]["forename"] == "Michael" and calls[0][1]["postcode"] == "LS27 8RR"


def test_route_method_api(monkeypatch):
    resp, calls = _route(monkeypatch, method="api", username="u", password="p")
    assert [c[0] for c in calls] == ["api"]
    assert "username" not in calls[0][1] and calls[0][1]["surname"] == "Smith"
    assert b'"source":"idu_api"' in resp.body


def test_route_server_default_api(monkeypatch):
    _, calls = _route(monkeypatch, env_value="api")
    assert [c[0] for c in calls] == ["api"]


def test_route_unknown_method_is_an_error_not_a_search(monkeypatch):
    resp, calls = _route(monkeypatch, method="gateway")
    assert calls == [] and resp.status_code == 200
    assert b'"code":"invalid"' in resp.body and b'"status":"error"' in resp.body


def test_run_idu_api_search_builds_config_and_runs(monkeypatch, tmp_path):
    seen = {}

    def fake_search(config):
        seen["config"] = config
        return {"code": "ok"}

    import scrapers.idu_api as pkg
    from app.core import concurrency
    monkeypatch.setattr(pkg, "search", fake_search)

    async def call():
        # The route runs under capacity control since Phase 2: start it as the
        # app's lifespan does (Q33, test-only change).
        await concurrency.start(environ={}, overrides={"SCRAPER_LOCK_DIR": str(tmp_path),
                                                       "SCRAPER_STATS_LOG_SECONDS": 0})
        try:
            return await app_service.run_idu_api_search(forename="A", surname="B", mobile=None,
                                                        not_a_field="x")
        finally:
            await concurrency.shutdown(1)
    out = asyncio.run(call())
    assert out == {"code": "ok"}
    assert seen["config"].forename == "A" and seen["config"].mobile == ""


# ── a person IDU could not match ──────────────────────────────────────────────
# Portal, "How the IDU REST service works": the actions run only "if the IDU
# service can confidently match the provided PII to a single individual".

def test_person_not_matched_is_no_match_not_clear():
    unmatched = {k: v for k, v in CLEAN.items()
                 if k not in ("address_verification", "dob_verification", "death_screening",
                              "pep_screening", "sanction_screening", "insolvency_screening",
                              "ccj_screening", "company_officer_screening", "credit_active")}
    out, _, _ = _search(_token(), _created(unmatched))
    assert out["code"] == "no_match" and "match the details" in out["error"]
    assert out["search_id"] == REPORT_ID and out["summary_items"] == []
    assert _cat_reads(out)["status"] == "error"
