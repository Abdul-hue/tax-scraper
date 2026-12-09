"""
PropertyData client and valuation lookup, driven by a fake HTTP session. The fixtures are
a trimmed real /property answer for 15 Coatham Vale, TS16 0RA (Dec 2026).
"""
import copy

import pytest

from scrapers.propertydata.client import PropertyDataClient, PropertyDataError
from scrapers.propertydata.evidence import build_evidence_html
from scrapers.propertydata.lookup import full_address, value_property

PROPERTY = {
    "status": "success", "api_calls_cost": 20, "uprn": "100110169183",
    "data": {
        "identity": {"data_status": "found", "uprn": "100110169183",
                     "address": "15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA",
                     "address_parts": {"postcode": "TS16 0RA"}, "classification": "Detached"},
        "title": {"data_status": "found", "titles": [
            {"title_number": "CE67233", "title_class": "Absolute freehold title", "tenure": "freehold"}]},
        "building": {"data_status": "found", "internal_area_sqf": 753, "habitable_rooms": 4,
                     "estimated_bedrooms": 2, "property_type": "House",
                     "construction_age_band": "England and Wales: 1976-1982", "energy_rating": "C"},
        "sales": {"data_status": "found", "transactions": [
            {"date": "2007-04-18", "price": 182500},
            {"date": "2021-09-22", "price": 220000},
            {"date": "1998-07-03", "price": 65750}]},
        "estimate": {"data_status": "found", "estimate": 250000, "lease_adjusted": False,
                     "confidence": "high", "short_lease": None,
                     "method": {"indexed_last_sale": 260000, "indexed_last_sale_weight": 0.93}},
        "council_tax": {"data_status": "found", "band": "C", "annual_charge": 2302},
        "constraints": {"flood_risk": {"data_status": "found", "flood_risk": "Very Low"}},
    },
}

AMBIGUOUS = {
    "status": "error", "code": "4601",
    "message": "This address has no house number, so it could be any of the 39 properties ...",
    "candidates": [
        {"uprn": "100110169170", "address": "1, COATHAM VALE, EAGLESCLIFFE, TS16 0RA", "classification": "Detached"},
        {"uprn": "100110169183", "address": "15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA", "classification": "Detached"},
    ],
}

SOLD_TERRACED = {
    "status": "success", "postcode": "B12 9SU", "type": "terraced_house", "max_age": 18,
    "data": {"points_analysed": 20, "radius": "0.39", "date_earliest": "2025-06-10",
             "date_latest": "2026-09-21", "average": 247050, "80pc_range": [155000, 310000],
             "raw_data": [
                 {"date": "2025-10-23", "address": "64, Mary Street, Balsall Heath, B12 9ST", "price": 215000,
                  "bedrooms": None, "type": "terraced_house", "tenure": "freehold"},
                 {"date": "2026-09-21", "address": "10, Laxford Close, B12 9TA", "price": 310000,
                  "bedrooms": None, "type": "terraced_house", "tenure": "freehold"}]},
}


def no_estimate_body():
    """/property answer for a found house with no sale, no EPC and so no estimate (39 Mary Street)."""
    body = copy.deepcopy(PROPERTY)
    body["data"]["identity"].update(address="39, MARY STREET, SPARKBROOK, BIRMINGHAM, B12 9SU",
                                    address_parts={"postcode": "B12 9SU"},
                                    classification_code="RD04", classification="Terraced")
    body["data"]["estimate"] = {"data_status": "none_found"}
    body["data"]["sales"] = {"data_status": "none_found", "transactions": []}
    body["data"]["building"] = {"data_status": "none_found"}
    return body


class FakeResponse:
    def __init__(self, body, status=200, headers=None):
        self._body, self.status_code, self.headers = body, status, headers or {}

    def json(self):
        return copy.deepcopy(self._body)


class FakeSession:
    """Plays back queued answers per endpoint and records every call."""

    def __init__(self, answers):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        endpoint = url.rsplit("/", 1)[-1]
        self.calls.append((endpoint, dict(params or {}), dict(headers or {})))
        return self.answers[endpoint].pop(0)


def make_client(tmp_path, answers, cache_days=7):
    session = FakeSession(answers)
    client = PropertyDataClient(api_key="test-key", cache_days=cache_days,
                                cache_dir=tmp_path, session=session)
    return client, session


# ── address handling ────────────────────────────────────────────────────────

def test_full_address_appends_missing_postcode():
    assert full_address("15 Coatham Vale, Stockton-On-Tees", "ts16 0ra") == "15 Coatham Vale, Stockton-On-Tees, TS16 0RA"


def test_full_address_keeps_postcode_already_present():
    assert full_address("15 Coatham Vale, TS16 0RA", "TS160RA") == "15 Coatham Vale, TS16 0RA"


# ── valuation ───────────────────────────────────────────────────────────────

def test_valuation_maps_estimate_sales_and_facts(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    r = value_property("15 Coatham Vale, Stockton-On-Tees", "TS16 0RA", client=client)

    assert r.success and r.error is None
    assert session.calls[0][1] == {"address": "15 Coatham Vale, Stockton-On-Tees, TS16 0RA"}
    assert session.calls[0][2]["X-API-Key"] == "test-key"
    assert (r.estimate, r.estimate_value, r.confidence) == ("£250,000", 250000, "high")
    assert r.uprn == "100110169183"
    assert r.matched_address == "15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA"
    # newest sale first, whatever order the API used
    assert [s["date"] for s in r.sale_history] == ["22 Sep 2021", "18 Apr 2007", "03 Jul 1998"]
    assert r.sale_history[0] == {"date": "22 Sep 2021", "price": "£220,000", "price_value": 220000}
    assert (r.last_sold, r.last_sold_price) == ("22 Sep 2021", 220000)
    assert (r.change_since_last_sold, r.change_since_last_sold_pct) == ("+£30,000", "+13.6%")
    assert set(r.to_dict()) == {
        "scraped_at", "query_address", "postcode", "uprn", "matched_address", "estimate",
        "estimate_value", "confidence", "last_sold", "last_sold_price", "change_since_last_sold",
        "change_since_last_sold_pct", "sale_history", "candidates", "nearby_sales", "screenshot_url",
        "error", "error_code", "success",
    }


def test_valuation_is_cached_and_free_the_second_time(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    value_property("15 Coatham Vale, TS16 0RA", client=client)
    again = value_property("15 coatham vale, ts16 0ra", client=client)  # same address, different case

    assert len(session.calls) == 1
    assert again.success and again.estimate_value == 250000


def test_cache_files_never_contain_the_api_key(tmp_path):
    client, _ = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    value_property("15 Coatham Vale, TS16 0RA", client=client)
    for f in tmp_path.iterdir():
        assert "test-key" not in f.read_text(encoding="utf-8") and "test-key" not in f.name


def test_ambiguous_address_returns_candidates(tmp_path):
    client, _ = make_client(tmp_path, {"property": [FakeResponse(AMBIGUOUS, status=404)]})
    r = value_property("Coatham Vale, TS16 0RA", client=client)

    assert not r.success and r.error_code == "4601"
    assert "pick the right one" in r.error
    assert r.candidates[1] == {"uprn": "100110169183", "address": "15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA"}


def test_errors_are_not_cached(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(AMBIGUOUS, status=404),
                                                          FakeResponse(AMBIGUOUS, status=404)]})
    value_property("Coatham Vale, TS16 0RA", client=client)
    value_property("Coatham Vale, TS16 0RA", client=client)
    assert len(session.calls) == 2


def test_valuation_by_uprn(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    r = value_property(uprn="100110169183", client=client)
    assert session.calls[0][1] == {"uprn": "100110169183"}
    assert r.success


def test_no_estimate_keeps_sales_but_reports_error(tmp_path):
    body = copy.deepcopy(PROPERTY)
    body["data"]["estimate"] = {"data_status": "none_found"}
    client, _ = make_client(tmp_path, {"property": [FakeResponse(body)],
                                       "sold-prices": [FakeResponse(SOLD_TERRACED)]})
    r = value_property("15 Coatham Vale, TS16 0RA", client=client)

    assert not r.success and r.error_code == "no_estimate"
    assert len(r.sale_history) == 3


def test_missing_input_makes_no_call(tmp_path):
    client, session = make_client(tmp_path, {})
    r = value_property("", client=client)
    assert r.error_code == "missing_input" and session.calls == []


def test_missing_key_is_reported_without_calling(tmp_path):
    session = FakeSession({})
    client = PropertyDataClient(api_key="", cache_dir=tmp_path, session=session)
    r = value_property("15 Coatham Vale, TS16 0RA", client=client)
    assert r.error_code == "not_configured" and "PROPERTYDATA_API_KEY" in r.error
    assert session.calls == []


def test_out_of_credits_is_friendly(tmp_path):
    body = {"status": "error", "code": "X04", "message": "Monthly API credit limit exceeded"}
    client, _ = make_client(tmp_path, {"property": [FakeResponse(body, status=403)]})
    r = value_property("15 Coatham Vale, TS16 0RA", client=client)
    assert r.error_code == "X04" and "credit limit" in r.error


# ── retries ─────────────────────────────────────────────────────────────────

def test_rate_limit_waits_for_retry_after_then_succeeds(tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr("scrapers.propertydata.client.time.sleep", slept.append)
    limited = FakeResponse({"status": "error", "code": "X14", "message": "Rate limited"},
                           status=429, headers={"Retry-After": "7"})
    client, session = make_client(tmp_path, {"property": [limited, FakeResponse(PROPERTY)]})

    r = value_property("15 Coatham Vale, TS16 0RA", client=client)
    assert r.success and slept == [7.0] and len(session.calls) == 2


def test_rate_limit_gives_up_after_max_retries(tmp_path, monkeypatch):
    monkeypatch.setattr("scrapers.propertydata.client.time.sleep", lambda s: None)
    limited = {"status": "error", "code": "X14", "message": "Rate limited"}
    client, session = make_client(tmp_path, {"property": [FakeResponse(limited, 429) for _ in range(3)]})

    with pytest.raises(PropertyDataError) as e:
        client.get("property", {"address": "x"})
    assert e.value.code == "X14" and len(session.calls) == 3


def test_cached_result_keeps_the_original_retrieval_time(tmp_path):
    client, _ = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    first = value_property("15 Coatham Vale, TS16 0RA", client=client)
    again = value_property("15 Coatham Vale, TS16 0RA", client=client)
    assert first.scraped_at and again.scraped_at == first.scraped_at


# ── evidence image ──────────────────────────────────────────────────────────

def test_evidence_page_shows_the_result_and_says_where_it_came_from(tmp_path):
    client, _ = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    page = build_evidence_html(value_property("15 Coatham Vale, TS16 0RA", client=client))
    for text in ("15, COATHAM VALE, EAGLESCLIFFE, TS16 0RA", "£250,000", "High", "100110169183",
                 "£220,000 on 22 Sep 2021", "+£30,000 (+13.6%)", "18 Apr 2007", "£182,500",
                 "PropertyData API", "not a screenshot of a website"):
        assert text in page, text


def test_evidence_page_escapes_the_searched_address():
    from scrapers.propertydata.models import PropertyValuation
    page = build_evidence_html(PropertyValuation(query_address="<script>x</script>", estimate="£1"))
    assert "<script>x" not in page and "&lt;script&gt;" in page


def test_no_estimate_explains_missing_sales_and_epc(tmp_path):
    body = copy.deepcopy(PROPERTY)
    body["data"]["estimate"] = {"data_status": "none_found"}
    body["data"]["sales"] = {"data_status": "none_found", "transactions": []}
    body["data"]["building"] = {"data_status": "none_found"}
    client, _ = make_client(tmp_path, {"property": [FakeResponse(body)],
                                       "sold-prices": [FakeResponse(SOLD_TERRACED)]})
    r = value_property("39 Mary Street, Birmingham, B12 9SU", client=client)

    assert not r.success and r.error_code == "no_estimate"
    assert "no recorded sale" in r.error and "no EPC certificate" in r.error
    assert r.matched_address  # the property itself was found



# ── nearby sales fallback ───────────────────────────────────────────────────

def test_no_estimate_falls_back_to_nearby_sales_of_the_same_type(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(no_estimate_body())],
                                             "sold-prices": [FakeResponse(SOLD_TERRACED)]})
    r = value_property("39 Mary Street, Balsall Heath, Birmingham, B12 9SU", client=client)

    assert not r.success and r.error_code == "no_estimate"
    assert session.calls[1][:2] == ("sold-prices", {"postcode": "B12 9SU", "type": "terraced_house"})
    n = r.to_dict()["nearby_sales"]
    assert (n["label"], n["postcode"], n["sales_analysed"]) == ("Terraced houses", "B12 9SU", 20)
    assert (n["average"], n["average_value"]) == ("£247,050", 247050)
    assert (n["range"], n["range_low"], n["range_high"]) == ("£155,000 - £310,000", 155000, 310000)
    assert (n["date_earliest"], n["date_latest"]) == ("10 Jun 2025", "21 Sep 2026")
    # newest first
    assert n["sales"][0] == {"date": "21 Sep 2026", "address": "10, Laxford Close, B12 9TA",
                             "price": "£310,000", "price_value": 310000, "bedrooms": None, "tenure": "Freehold"}


def test_no_nearby_sales_call_when_there_is_an_estimate(tmp_path):
    client, session = make_client(tmp_path, {"property": [FakeResponse(PROPERTY)]})
    r = value_property("15 Coatham Vale, TS16 0RA", client=client)
    assert r.success and r.nearby_sales is None and len(session.calls) == 1


def test_unknown_property_type_uses_all_types(tmp_path):
    body = no_estimate_body()
    body["data"]["identity"].update(classification_code="RD01", classification="Caravan")
    client, session = make_client(tmp_path, {"property": [FakeResponse(body)],
                                             "sold-prices": [FakeResponse(SOLD_TERRACED)]})
    r = value_property("39 Mary Street, B12 9SU", client=client)
    assert session.calls[1][1] == {"postcode": "B12 9SU"}
    assert r.nearby_sales.label == "All property types" and r.nearby_sales.property_type == ""


def test_nearby_sales_failure_keeps_the_no_estimate_answer(tmp_path):
    no_data = {"status": "error", "code": "X08", "message": "Insufficient data"}
    client, _ = make_client(tmp_path, {"property": [FakeResponse(no_estimate_body())],
                                       "sold-prices": [FakeResponse(no_data, 404)]})
    r = value_property("39 Mary Street, B12 9SU", client=client)
    assert r.error_code == "no_estimate" and "no recorded sale" in r.error
    assert r.nearby_sales is None


def test_evidence_page_for_no_estimate_shows_reason_and_nearby_sales(tmp_path):
    client, _ = make_client(tmp_path, {"property": [FakeResponse(no_estimate_body())],
                                       "sold-prices": [FakeResponse(SOLD_TERRACED)]})
    page = build_evidence_html(value_property("39 Mary Street, B12 9SU", client=client))
    for text in ("No estimate", "no recorded sale", "Nearby sales: terraced houses near B12 9SU",
                 "not a valuation of this property", "£247,050", "£155,000 - £310,000",
                 "64, Mary Street, Balsall Heath, B12 9ST"):
        assert text in page, text
