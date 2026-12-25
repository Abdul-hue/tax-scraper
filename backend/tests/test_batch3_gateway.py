"""Batch 3, Business Gateway (guide §C.15.9: 3b-S, 3b-3, 3b-2, F8, F9, F10), offline.

The invariant: once a paid official-copy order may have reached HM Land
Registry, an outcome this code cannot confirm is ``code "transport"``,
``stage "unknown"``. It is never ``config`` or ``unexpected``, which CAT reads
as "nothing was bought" and answers with "Order again". And no later poll turns
it into a second order.

Covered: failures before the order is sent (unchanged), after it is sent, while
its reply is read, while documents are saved, while the result is stored, and
on later polls. Also the missing title plan on a successful order (3b-2), and
the unchanged busy reply. F8/F9: the real client's HTTP handling on canned
failures -- an order request that certainly never left this server keeps
``transport``/``oc1``; a timeout, a reset, an empty HTTP error or a reply that is
not a Business Gateway response gives ``unknown``; a genuine SOAP fault keeps
``fault``. F10: no order is sent without its stored ``in_progress`` marker; a
final result that cannot be stored leaves the marker; a missing or unreadable
record reads ``unknown`` -- the absence of a record never proves that nothing
was ordered.

Nothing here reaches HMLR: the client is a fake, or the real client with its
HTTP call replaced by a canned SOAP body. Files go to temporary directories.

Run from backend/:
    pytest tests/test_batch3_gateway.py -v
"""
from __future__ import annotations

import base64
import binascii
import errno
import http.client
import io
import shutil
import socket
import ssl
import urllib.error
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers.landregistry_bg import service as s  # noqa: E402
from scrapers.landregistry_bg import client as bg_client  # noqa: E402
from scrapers.landregistry_bg.client import (  # noqa: E402
    BGError, BGMalformedResponse, BGTransportError, BusinessGatewayClient)
from scrapers.landregistry_bg.config import BGConfig  # noqa: E402
from tests.test_landregistry_bg_service import (  # noqa: E402
    FakeClient, _title, epd_success, oc1_success)

# CAT's reading of a reply (case-assessment-tool `staging` a971f3ed, read only,
# cases/declared/services/land_registry_order.py). Copied, not imported: CAT is
# another repository. `_NOTHING_BOUGHT` (:102) brings the Order button back;
# `_look_for_reply` (:1377-1380) returns a stored result as it is only for these
# codes, or `transport` with stage "epd"/"unknown", `in_progress`, `unreachable`.
# For anything else it polls HMLR, and a not-found poll becomes FAILED.
CAT_NOTHING_BOUGHT = {"no_title", "rejected", "invalid", "fault", "config", "unexpected",
                      "unreachable", "title_only"}
CAT_FINAL = {"ok", "multiple_titles", "no_title", "rejected", "no_document", "invalid",
             "fault", "config", "unexpected", "title_only"}

BASE = "CAT7P0gw"
POSTCODE = dict(house="99", postcode="TQ56 4HY")


def cat_returns_stored_unchanged(r: dict) -> bool:
    """CAT `_look_for_reply`'s rule for a stored result (copied, :1377-1380)."""
    code, stage = r.get("code"), r.get("stage")
    return (code in CAT_FINAL or (code == "transport" and stage == "epd") or code == "in_progress"
            or code == "unreachable" or (code == "transport" and stage == "unknown"))


class _GatewayCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="batch3_gw_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "locks").mkdir()
        for p in (mock.patch.object(s, "DOWNLOAD_DIR", str(self.tmp)),
                  mock.patch.object(s, "SCREENSHOT_DIR", str(self.tmp)),
                  mock.patch.object(s, "RESULTS_DIR", str(self.tmp / "results")),
                  mock.patch.object(s, "_lock_dir", return_value=str(self.tmp / "locks")),
                  mock.patch.object(s, "_render_preview", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def order(self, client, **kw):
        kw.setdefault("customer_reference", "430142")
        kw.setdefault("message_id", BASE)
        return s.order(client=client, **kw)

    def order_raising(self, client, **kw):
        """order() that is expected to raise; returns the exception."""
        with self.assertLogs(s.logger, "ERROR"):
            with self.assertRaises(Exception) as cm:
                self.order(client, **kw)
        return cm.exception

    def stored(self, base=BASE):
        return s.stored_result(base)

    def queued(self, base=BASE):
        """The record order() keeps for a queued address search: what an EPD poll
        starts from (F10: an EPD poll with no record at all is refused)."""
        (self.tmp / "results").mkdir(exist_ok=True)
        s._store_result(base, {**s._empty_result("430142"), "code": "pending", "stage": "epd"})

    def assert_outcome_unknown(self, r, detail=None):
        self.assertEqual((r["code"], r["stage"]), ("transport", "unknown"), r.get("error"))
        self.assertTrue(s.is_outcome_unknown(r))
        self.assertTrue(r["error"].startswith("The official copy order may have been placed and charged"))
        self.assertTrue(r["error"].endswith("Check the HMLR portal before ordering again."))
        if detail is not None:
            self.assertIn(detail, r["error"])
        # CAT: not "nothing bought"; returned as stored, so no HMLR poll, no FAILED.
        self.assertNotIn(r["code"], CAT_NOTHING_BOUGHT)
        self.assertTrue(cat_returns_stored_unchanged(r))


# ── before the order is sent: unchanged ──────────────────────────────────────
class BeforeTheOrderTests(_GatewayCase):

    def test_a_config_error_at_setup_is_still_config(self):
        with mock.patch.object(s, "BusinessGatewayClient", side_effect=FileNotFoundError("cert missing")), \
                self.assertLogs(s.logger, "ERROR"):
            r = self.order(None, **POSTCODE)
        self.assertEqual((r["code"], r["stage"], r["error"]), ("config", "", "cert missing"))
        self.assertEqual(self.stored()["code"], "config")

    def test_a_value_error_in_the_address_search_is_still_config(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(epd=ValueError("bad search")), **POSTCODE)
        self.assertEqual((r["code"], r["stage"]), ("config", "epd"))

    def test_a_transport_error_in_the_address_search_is_still_transport_at_epd(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(epd=BGTransportError("down")), **POSTCODE)
        self.assertEqual((r["code"], r["stage"]), ("transport", "epd"))

    def test_an_unexpected_error_at_setup_is_stored_as_unexpected_and_raised(self):
        with mock.patch.object(s, "BusinessGatewayClient", side_effect=ssl.SSLError("bad key")):
            exc = self.order_raising(None, **POSTCODE)
        self.assertIsInstance(exc, ssl.SSLError)
        stored = self.stored()
        self.assertEqual((stored["code"], stored["stage"], stored["error"]),
                         ("unexpected", "", s.MSG_UNEXPECTED_BEFORE_ORDER))
        self.assertNotIn("bad key", stored["error"])

    def test_an_unexpected_error_in_the_address_search_orders_nothing(self):
        client = FakeClient(epd=RuntimeError("boom"), oc1=oc1_success())
        exc = self.order_raising(client, **POSTCODE)
        self.assertEqual(str(exc), "boom")
        self.assertEqual(client.oc1_calls, [])
        self.assertEqual((self.stored()["code"], self.stored()["stage"]), ("unexpected", "epd"))

    def test_no_title_and_several_titles_are_unchanged(self):
        self.assertEqual(self.order(FakeClient(epd=epd_success()), **POSTCODE)["code"], "no_title")
        r = self.order(FakeClient(epd=epd_success(_title("A1"), _title("B2"))), **POSTCODE)
        self.assertEqual(r["code"], "multiple_titles")


# ── after the order is sent (3b-S, 3b-3) ─────────────────────────────────────
class AfterTheOrderTests(_GatewayCase):

    def test_a_value_error_after_the_order_is_unknown_not_config(self):
        for exc in (ValueError("bad document"), binascii.Error("Incorrect padding"),
                    FileNotFoundError("downloads folder gone")):
            with self.subTest(exc=type(exc).__name__):
                with self.assertLogs(s.logger, "ERROR"):
                    r = self.order(FakeClient(epd=epd_success(_title()), oc1=exc), **POSTCODE)
                self.assert_outcome_unknown(r, detail=str(exc))
                self.assertEqual(r["message_ids"]["oc1"], f"{BASE}-OC1")
                self.assertEqual(r["title_number"], "TT12345")
                self.assert_outcome_unknown(self.stored())

    def test_a_known_title_number_follows_the_same_rule(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(oc1=ValueError("x")), title_number="TT1")
        self.assert_outcome_unknown(r)

    def test_an_unknown_response_type_is_unknown_not_unexpected(self):
        oc = {"status": "unknown", "type_code": "99", "message_id": "x", "price": "7.00",
              "hmlr_reference": "HM9", "documents": []}
        r = self.order(FakeClient(epd=epd_success(_title()), oc1=oc), **POSTCODE)
        self.assert_outcome_unknown(r, detail="unexpected response type '99'")
        self.assertEqual((r["price"], r["hmlr_reference"]), ("7.00", "HM9"))
        self.assert_outcome_unknown(self.stored())

    def test_an_unexpected_error_after_the_order_is_stored_as_unknown_and_raised(self):
        for exc in (zipfile.BadZipFile("not a zip"), zlib.error("bad data"),
                    PermissionError("no write access to /srv/x"), KeyError("documents")):
            with self.subTest(exc=type(exc).__name__):
                got = self.order_raising(FakeClient(epd=epd_success(_title()), oc1=exc), **POSTCODE)
                self.assertIs(got, exc)                    # HTTP 500 as before (option B)
                stored = self.stored()
                self.assert_outcome_unknown(stored, detail=type(exc).__name__)
                self.assertNotIn("/srv/x", stored["error"])
                self.assertNotEqual(stored["code"], "in_progress")

    def test_a_transport_error_on_the_order_is_unknown_unless_it_never_left(self):
        # F8 (approved after the first Gateway session): see F8F9Tests below.
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(epd=epd_success(_title()), oc1=BGTransportError("timed out")),
                           **POSTCODE)
        self.assert_outcome_unknown(r, detail="timed out")
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(epd=epd_success(_title()),
                                      oc1=BGTransportError("refused", may_have_arrived=False)),
                           **POSTCODE)
        self.assertEqual((r["code"], r["stage"]), ("transport", "oc1"))

    def test_a_soap_fault_on_the_order_is_unchanged(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(oc1=BGError("SOAP fault x: y")), title_number="TT1")
        self.assertEqual((r["code"], r["stage"]), ("fault", "oc1"))

    def test_an_order_without_a_message_id_returns_unknown_and_stores_nothing(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(oc1=ValueError("x")), title_number="TT1", message_id="")
        self.assert_outcome_unknown(r)
        self.assertFalse((self.tmp / "results").exists() and any((self.tmp / "results").iterdir()))


# ── reading the reply: the real client parser on canned SOAP bodies ──────────
def _real_client():
    c = BusinessGatewayClient.__new__(BusinessGatewayClient)
    c.cfg = BGConfig(env="test", base_url="https://bg.example.invalid", username="u", password="p",
                     cert_file="", key_file="", ca_file="")
    return c


def _oc1_body(type_code="30", blob="", fmt="PDF"):
    att = (f'<Attachment><Title>Register</Title><EmbeddedFileBinaryObject format="{fmt}" '
           f'filename="register.pdf">{blob}</EmbeddedFileBinaryObject></Attachment>') if blob else ""
    return ET.fromstring(
        f"<Body><r><GatewayResponse><TypeCode>{type_code}</TypeCode><Results>"
        f"<ActualPrice><GrossPriceAmount>7.00</GrossPriceAmount></ActualPrice>"
        f"<HMLRReference><Reference>HM1</Reference></HMLRReference>{att}"
        f"</Results></GatewayResponse></r></Body>")


class ReadingTheReplyTests(_GatewayCase):

    def run_real(self, body):
        client = _real_client()
        with mock.patch.object(BusinessGatewayClient, "call", return_value=body):
            return self.order(client, title_number="TT1")

    def test_a_document_that_cannot_be_decoded_is_unknown(self):
        with self.assertLogs(s.logger, "ERROR"):
            r = self.run_real(_oc1_body(blob="abc"))           # bad base64 padding
        self.assert_outcome_unknown(r)
        self.assert_outcome_unknown(self.stored())

    def test_a_zip_that_cannot_be_opened_is_unknown_and_raised(self):
        blob = base64.b64encode(b"not a zip file").decode()
        client = _real_client()
        with mock.patch.object(BusinessGatewayClient, "call", return_value=_oc1_body(blob=blob, fmt="ZIP")):
            exc = self.order_raising(client, title_number="TT1")
        self.assertIsInstance(exc, zipfile.BadZipFile)
        self.assert_outcome_unknown(self.stored())

    def test_an_unknown_type_code_is_unknown(self):
        r = self.run_real(_oc1_body(type_code="77"))
        self.assert_outcome_unknown(r, detail="'77'")

    def test_a_readable_reply_is_still_ok(self):
        blob = base64.b64encode(b"%PDF-1.4 register").decode()
        r = self.run_real(_oc1_body(blob=blob))
        self.assertEqual((r["code"], r["stage"], r["error"]), ("ok", "oc1", None))


# ── saving the documents ─────────────────────────────────────────────────────
class SavingTheDocumentsTests(_GatewayCase):

    def test_a_save_failure_after_the_order_is_unknown_and_raised(self):
        with mock.patch.object(s, "_save_documents", side_effect=OSError("disk full")):
            exc = self.order_raising(FakeClient(oc1=oc1_success()), title_number="TT1")
        self.assertEqual(str(exc), "disk full")
        self.assert_outcome_unknown(self.stored())
        self.assertNotIn("disk full", self.stored()["error"])

    def test_a_save_failure_that_is_a_value_error_is_unknown(self):
        with mock.patch.object(s, "_save_documents", side_effect=ValueError("bad name")), \
                self.assertLogs(s.logger, "ERROR"):
            r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1")
        self.assert_outcome_unknown(r, detail="bad name")


# ── storing the result ───────────────────────────────────────────────────────
class StoringTheResultTests(_GatewayCase):

    def failing_second_write(self):
        real = s.atomic_write_json
        calls = []

        def write(path, data, **kw):
            calls.append(data.get("code"))
            if len(calls) > 1:
                raise OSError("store failed")
            return real(path, data, **kw)
        return mock.patch.object(s, "atomic_write_json", write), calls

    def test_the_caller_still_gets_unknown_when_the_store_fails(self):
        patch, calls = self.failing_second_write()
        with patch, self.assertLogs(s.logger, "WARNING"):
            r = self.order(FakeClient(oc1=ValueError("x")), title_number="TT1")
        self.assert_outcome_unknown(r)
        self.assertEqual(calls, ["in_progress", "transport"])
        # What CAT then reads is the in_progress marker: a note, never FAILED.
        self.assertEqual(self.stored()["code"], "in_progress")
        self.assertTrue(cat_returns_stored_unchanged(self.stored()))

    def test_the_original_error_is_raised_when_the_store_fails(self):
        patch, calls = self.failing_second_write()
        with patch:
            exc = self.order_raising(FakeClient(oc1=zipfile.BadZipFile("z")), title_number="TT1")
        self.assertIsInstance(exc, zipfile.BadZipFile)
        self.assertEqual(calls, ["in_progress", "transport"])
        self.assertEqual(self.stored()["code"], "in_progress")

    def test_a_lock_failure_before_the_order_sends_nothing(self):
        # F10-a (before F10 the order went on without its marker).
        client = FakeClient(oc1=ValueError("x"))
        with mock.patch.object(s, "_result_lock", side_effect=s.ResultLockUnavailable("no lock")), \
                self.assertLogs(s.logger, "WARNING"):
            r = self.order(client, title_number="TT1")
        self.assertEqual((r["code"], r["stage"]), ("unreachable", ""))
        self.assertEqual(client.oc1_calls, [])

    def test_the_unknown_result_is_stored_before_the_error_is_raised(self):
        seen = {}
        real = s._store_result

        def spy(mid, res):
            ok = real(mid, res)
            seen.setdefault("codes", []).append(s.stored_result(mid)["code"])
            return ok
        with mock.patch.object(s, "_store_result", spy):
            self.order_raising(FakeClient(oc1=zlib.error("z")), title_number="TT1")
        self.assertEqual(seen["codes"], ["in_progress", "transport"])


# ── later polls ──────────────────────────────────────────────────────────────
class LaterPollTests(_GatewayCase):

    def test_an_epd_poll_after_an_unknown_order_returns_it_and_orders_nothing(self):
        with self.assertLogs(s.logger, "ERROR"):
            self.order(FakeClient(epd=epd_success(_title()), oc1=ValueError("x")), **POSTCODE)
        client = FakeClient(epd=epd_success(_title()), oc1=oc1_success())
        again = s.poll("epd", f"{BASE}-EPD", "430142", client=client)
        self.assert_outcome_unknown(again)
        self.assertEqual((client.epd_calls, client.oc1_calls), ([], []))
        self.assert_outcome_unknown(self.stored())

    def test_an_epd_poll_that_orders_into_an_unknown_outcome_never_orders_twice(self):
        self.queued()
        client = FakeClient(epd=epd_success(_title()), oc1=ValueError("x"))
        with self.assertLogs(s.logger, "ERROR"):
            first = s.poll("epd", f"{BASE}-EPD", "430142", client=client)
        self.assert_outcome_unknown(first)
        client.oc1 = oc1_success()
        for _ in range(3):
            again = s.poll("epd", f"{BASE}-EPD", "430142", client=client)
            self.assert_outcome_unknown(again)
        self.assertEqual(len(client.oc1_calls), 1)
        self.assertEqual(len(client.epd_calls), 1)

    def test_an_epd_poll_that_fails_unexpectedly_after_ordering_stores_unknown(self):
        self.queued()
        client = FakeClient(epd=epd_success(_title()), oc1=zipfile.BadZipFile("z"))
        with self.assertLogs(s.logger, "ERROR"), self.assertRaises(zipfile.BadZipFile):
            s.poll("epd", f"{BASE}-EPD", "430142", client=client)
        self.assert_outcome_unknown(self.stored())
        client.oc1 = oc1_success()
        self.assert_outcome_unknown(s.poll("epd", f"{BASE}-EPD", "430142", client=client))
        self.assertEqual(len(client.oc1_calls), 1)

    def test_an_epd_poll_that_fails_before_ordering_may_be_polled_again(self):
        self.queued()
        client = FakeClient(epd=RuntimeError("boom"))
        with self.assertLogs(s.logger, "ERROR"), self.assertRaises(RuntimeError):
            s.poll("epd", f"{BASE}-EPD", "430142", client=client)
        self.assertEqual((self.stored()["code"], self.stored()["stage"]), ("unexpected", "epd"))
        client.epd, client.oc1 = epd_success(_title()), oc1_success()
        self.assertEqual(s.poll("epd", f"{BASE}-EPD", "430142", client=client)["code"], "ok")
        self.assertEqual(len(client.oc1_calls), 1)

    def test_collecting_an_order_that_cannot_be_read_is_unknown_not_config(self):
        for exc in (ValueError("bad"), binascii.Error("pad")):
            with self.subTest(exc=type(exc).__name__):
                with self.assertLogs(s.logger, "ERROR"):
                    r = s.poll("oc1", f"{BASE}-OC1", "430142", title_number="TT1",
                               client=FakeClient(oc1=exc))
                self.assert_outcome_unknown(r)
                self.assertEqual(r["message_ids"]["oc1"], f"{BASE}-OC1")
                self.assert_outcome_unknown(self.stored())

    def test_collecting_with_a_broken_setup_is_unknown_not_config(self):
        # The order being collected exists; a missing certificate says nothing about it.
        with mock.patch.object(s, "BusinessGatewayClient", side_effect=FileNotFoundError("cert")), \
                self.assertLogs(s.logger, "ERROR"):
            r = s.poll("oc1", f"{BASE}-OC1", "430142")
        self.assert_outcome_unknown(r)

    def test_collecting_an_unknown_response_type_is_unknown(self):
        oc = {"status": "unknown", "type_code": "5", "message_id": "x", "documents": []}
        self.assert_outcome_unknown(s.poll("oc1", f"{BASE}-OC1", "430142", client=FakeClient(oc1=oc)))

    def test_collecting_that_fails_unexpectedly_stores_unknown_and_raises(self):
        with self.assertLogs(s.logger, "ERROR"), self.assertRaises(zlib.error):
            s.poll("oc1", f"{BASE}-OC1", "430142", client=FakeClient(oc1=zlib.error("z")))
        self.assert_outcome_unknown(self.stored())

    def test_collecting_without_a_base_stores_nothing(self):
        with self.assertLogs(s.logger, "ERROR"), self.assertRaises(zlib.error):
            s.poll("oc1", "NOSUFFIX123", "430142", client=FakeClient(oc1=zlib.error("z")))
        self.assertFalse((self.tmp / "results").exists() and any((self.tmp / "results").iterdir()))

    def test_a_bad_message_id_is_still_invalid(self):
        r = s.poll("oc1", "no spaces allowed", "430142", client=FakeClient())
        self.assertEqual(r["code"], "invalid")

    def test_the_stage_oc1_guard_is_unchanged(self):
        with self.assertLogs(s.logger, "ERROR"):
            self.order(FakeClient(epd=epd_success(_title()),
                                  oc1=BGTransportError("t", may_have_arrived=False)), **POSTCODE)
        client = FakeClient(epd=epd_success(_title()), oc1=oc1_success())
        again = s.poll("epd", f"{BASE}-EPD", "430142", client=client)
        self.assertEqual((again["code"], again["stage"]), ("transport", "oc1"))
        self.assertEqual(client.oc1_calls, [])


# ── F8 / F9: the real client's HTTP handling on canned failures ──────────────
SOAP_FAULT = (b'<Envelope><Body><Fault><faultcode>soap:Server</faultcode>'
              b'<faultstring>Request refused</faultstring></Fault></Body></Envelope>')
HTML_PAGE = b"<html><body><h1>502 Bad Gateway</h1></body></html>"
NO_BODY = b"<Envelope><Header/></Envelope>"
NO_GATEWAY_RESPONSE = b"<Envelope><Body><r><Other/></r></Body></Envelope>"
EPD_ONE_TITLE = (b"<Envelope><Body><r><GatewayResponse><TypeCode>30</TypeCode><Results>"
                 b"<Title><TitleNumber>TT12345</TitleNumber><TenureInformation><TenureTypeCode>10"
                 b"</TenureTypeCode></TenureInformation></Title></Results></GatewayResponse></r>"
                 b"</Body></Envelope>")


class _Answer:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.raw


def _http_error(code, body=b""):
    return urllib.error.HTTPError("https://bg.example.invalid/x", code, "error", {}, io.BytesIO(body))


#: What the opener does, and whether the request may have reached HMLR. An
#: HTTPError is built per call (a lambda): its body can be read only once.
NEVER_SENT = {
    "connection refused": urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused")),
    "host not found": urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")),
    "network unreachable": urllib.error.URLError(OSError(errno.ENETUNREACH, "unreachable")),
    "server certificate rejected": urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")),
}
MAY_HAVE_ARRIVED = {
    "timeout while connecting or sending": urllib.error.URLError(TimeoutError("timed out")),
    "reset while sending": urllib.error.URLError(ConnectionResetError(errno.ECONNRESET, "reset")),
    "other TLS error": urllib.error.URLError(ssl.SSLError("bad record mac")),
    "timeout reading the reply": TimeoutError("The read operation timed out"),
    "connection dropped before the reply": http.client.RemoteDisconnected("closed"),
    "empty HTTP 502": lambda: _http_error(502),
}
MALFORMED = {"HTML page with 200": _Answer(HTML_PAGE), "HTML page with 502": lambda: _http_error(502, HTML_PAGE),
             "no SOAP Body": _Answer(NO_BODY), "no GatewayResponse": _Answer(NO_GATEWAY_RESPONSE)}
GENUINE_FAULT = {"SOAP fault with 500": lambda: _http_error(500, SOAP_FAULT), "SOAP fault with 200": _Answer(SOAP_FAULT)}


def _client_answering(by_service):
    """The real client; its opener answers per service name (an exception or an _Answer)."""
    c = BusinessGatewayClient.__new__(BusinessGatewayClient)
    c.cfg = BGConfig(env="test", base_url="https://bg.example.invalid", username="u", password="p",
                     cert_file="", key_file="", ca_file="")
    seen = []

    def open_(req, timeout=None):
        service = req.full_url.rsplit("/", 1)[-1]
        seen.append(service)
        answer = by_service[service]
        if callable(answer):
            answer = answer()
        if isinstance(answer, BaseException):
            raise answer
        return answer
    c._opener = mock.Mock(open=open_)
    c.seen = seen
    return c


class F8F9ClientTests(unittest.TestCase):
    """The client tells the cases apart."""

    def call_raises(self, answer):
        c = _client_answering({"X": answer})
        with self.assertRaises(BGError) as cm:
            c._parse_oc1_response(c.call("X", "<b/>"), "m")
        return cm.exception

    def test_connection_only_failures_never_left(self):
        for name, answer in NEVER_SENT.items():
            with self.subTest(name):
                e = self.call_raises(answer)
                self.assertIsInstance(e, BGTransportError)
                self.assertFalse(e.may_have_arrived)

    def test_everything_else_may_have_arrived(self):
        for name, answer in MAY_HAVE_ARRIVED.items():
            with self.subTest(name):
                e = self.call_raises(answer)
                self.assertIsInstance(e, BGTransportError)
                self.assertTrue(e.may_have_arrived)

    def test_an_unreadable_answer_is_malformed_not_a_fault(self):
        for name, answer in MALFORMED.items():
            with self.subTest(name):
                self.assertIsInstance(self.call_raises(answer), BGMalformedResponse)

    def test_a_soap_fault_stays_a_plain_fault(self):
        for name, answer in GENUINE_FAULT.items():
            with self.subTest(name):
                e = self.call_raises(answer)
                self.assertIs(type(e), BGError)
                self.assertIn("Request refused", str(e))

    def test_the_default_is_may_have_arrived(self):
        self.assertTrue(BGTransportError("x").may_have_arrived)
        self.assertFalse(bg_client._never_sent("a string reason"))
        self.assertFalse(bg_client._never_sent(TimeoutError(errno.ECONNREFUSED, "odd")))


class F8F9OrderTests(_GatewayCase):
    """What the order and its later polls return, and what CAT then does."""

    def order_with(self, oc1_answer, **kw):
        c = _client_answering({bg_client.OC1_SERVICE: oc1_answer})
        with self.assertLogs(s.logger, "ERROR"):
            return self.order(c, title_number="TT1", **kw)

    def test_an_order_request_that_never_left_keeps_transport_at_oc1(self):
        for name, answer in NEVER_SENT.items():
            with self.subTest(name):
                r = self.order_with(answer)
                self.assertEqual((r["code"], r["stage"]), ("transport", "oc1"))
                self.assertEqual(self.stored()["stage"], "oc1")

    def test_no_reply_to_an_order_that_may_have_arrived_is_unknown(self):
        for name, answer in MAY_HAVE_ARRIVED.items():
            with self.subTest(name):
                r = self.order_with(answer)
                self.assert_outcome_unknown(r)
                self.assertEqual(r["message_ids"]["oc1"], f"{BASE}-OC1")
                self.assert_outcome_unknown(self.stored())

    def test_a_malformed_reply_to_the_order_is_unknown(self):
        for name, answer in MALFORMED.items():
            with self.subTest(name):
                r = self.order_with(answer)
                self.assert_outcome_unknown(r)
                self.assert_outcome_unknown(self.stored())

    def test_a_genuine_soap_fault_on_the_order_stays_fault(self):
        for name, answer in GENUINE_FAULT.items():
            with self.subTest(name):
                r = self.order_with(answer)
                self.assertEqual((r["code"], r["stage"]), ("fault", "oc1"))
                self.assertIn("Request refused", r["error"])

    def test_failures_in_the_address_search_are_unchanged(self):
        for name, answer in {**NEVER_SENT, **MAY_HAVE_ARRIVED}.items():
            with self.subTest(name):
                c = _client_answering({bg_client.EPD_SERVICE: answer})
                with self.assertLogs(s.logger, "ERROR"):
                    r = self.order(c, **POSTCODE)
                self.assertEqual((r["code"], r["stage"]), ("transport", "epd"))
                self.assertEqual(c.seen, [bg_client.EPD_SERVICE])
        for name, answer in {**MALFORMED, **GENUINE_FAULT}.items():
            with self.subTest(name):
                c = _client_answering({bg_client.EPD_SERVICE: answer})
                with self.assertLogs(s.logger, "ERROR"):
                    r = self.order(c, **POSTCODE)
                self.assertEqual((r["code"], r["stage"]), ("fault", "epd"))

    def test_an_address_search_that_orders_into_a_timeout_is_unknown_and_not_ordered_again(self):
        c = _client_answering({bg_client.EPD_SERVICE: _Answer(EPD_ONE_TITLE),
                               bg_client.OC1_SERVICE: TimeoutError("timed out")})
        with self.assertLogs(s.logger, "ERROR"):
            r = self.order(c, **POSTCODE)
        self.assert_outcome_unknown(r)
        self.assertEqual(c.seen, [bg_client.EPD_SERVICE, bg_client.OC1_SERVICE])
        again = FakeClient(epd=epd_success(_title()), oc1=oc1_success())
        self.assert_outcome_unknown(s.poll("epd", f"{BASE}-EPD", "430142", client=again))
        self.assertEqual((again.epd_calls, again.oc1_calls), ([], []))

    def test_an_epd_poll_that_orders_into_a_timeout_or_malformed_reply_is_unknown(self):
        for name, answer in {"timeout": TimeoutError("timed out"), "html": _Answer(HTML_PAGE)}.items():
            with self.subTest(name):
                self.queued(f"{BASE}{name}")
                c = _client_answering({bg_client.EPD_POLL_SERVICE: _Answer(EPD_ONE_TITLE),
                                       bg_client.OC1_SERVICE: answer})
                with self.assertLogs(s.logger, "ERROR"):
                    r = s.poll("epd", f"{BASE}{name}-EPD", "430142", client=c)
                self.assert_outcome_unknown(r)
                self.assert_outcome_unknown(s.stored_result(f"{BASE}{name}"))

    def test_collecting_an_order_with_no_reply_stays_transport_at_oc1(self):
        # A collect orders nothing; CAT re-collects a queued order (its note path).
        c = _client_answering({bg_client.OC1_POLL_SERVICE: TimeoutError("timed out")})
        with self.assertLogs(s.logger, "ERROR"):
            r = s.poll("oc1", f"{BASE}-OC1", "430142", client=c)
        self.assertEqual((r["code"], r["stage"]), ("transport", "oc1"))

    def test_collecting_an_order_with_a_malformed_reply_is_unknown(self):
        for name, answer in MALFORMED.items():
            with self.subTest(name):
                c = _client_answering({bg_client.OC1_POLL_SERVICE: answer})
                with self.assertLogs(s.logger, "ERROR"):
                    r = s.poll("oc1", f"{BASE}-OC1", "430142", client=c)
                self.assert_outcome_unknown(r)

    def test_collecting_an_order_with_a_soap_fault_stays_fault(self):
        c = _client_answering({bg_client.OC1_POLL_SERVICE: _Answer(SOAP_FAULT)})
        with self.assertLogs(s.logger, "ERROR"):
            r = s.poll("oc1", f"{BASE}-OC1", "430142", client=c)
        self.assertEqual(r["code"], "fault")


# ── F10: the order record itself ─────────────────────────────────────────────
class F10RecordTests(_GatewayCase):
    """No order without its marker; a lost final store keeps the marker; no
    readable record is "unknown", never "not found"."""

    def failing_writes(self, fail_on):
        """atomic_write_json that fails on the given call numbers (1-based)."""
        real = s.atomic_write_json
        calls = []

        def write(path, data, **kw):
            calls.append(data.get("code"))
            if len(calls) in fail_on:
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, data, **kw)
        return mock.patch.object(s, "atomic_write_json", write), calls

    def assert_not_sent(self, r):
        self.assertEqual((r["code"], r["stage"]), ("unreachable", ""))
        from app.core.concurrency import MSG_UNUSABLE
        self.assertEqual(r["error"], MSG_UNUSABLE)
        self.assertIn(r["code"], CAT_NOTHING_BOUGHT)       # CAT may offer it again: nothing was sent

    def assert_safe_log(self, output):
        # No customer data or SOAP in any captured line.
        text = "\n".join(output)
        for secret in ("430142", "Envelope", "Password", "TT12345", "Test Street"):
            self.assertNotIn(secret, text)
        # No path in the F10 lines. The older "Could not store the result" warning
        # (unchanged by F10) keeps its exception text, which names the file.
        f10 = [m for m in output if any(k in m for k in ("NOT stored", "NOT sent", "nothing sent",
                                                          "could not be read"))]
        for line in f10:
            self.assertNotIn("/", line.split(":", 2)[-1], line)
            self.assertNotIn("\\", line, line)

    # F10-a
    def test_no_marker_no_order_and_no_http_request(self):
        c = _client_answering({})                          # any HTTP request would fail the test
        patch, calls = self.failing_writes({1})
        with patch, self.assertLogs(s.logger, "WARNING") as logs:
            r = self.order(c, title_number="TT1")
        self.assert_not_sent(r)
        self.assertEqual(c.seen, [])
        self.assertEqual(calls, ["in_progress"])
        self.assertEqual(self.stored()["error"], s.MSG_NO_RECORD)
        self.assertTrue(any(f"LR BG order {BASE} NOT sent" in m for m in logs.output), logs.output)
        self.assert_safe_log(logs.output)

    def test_a_lock_that_cannot_be_acquired_sends_nothing(self):
        from scrapers.common import locks
        c = _client_answering({})
        path = s._result_path(BASE)
        with mock.patch.object(s, "RESULT_LOCK_TIMEOUT_S", 0.2), \
                locks.path_lock(str(self.tmp / "locks"), path), \
                self.assertLogs(s.logger, "WARNING") as logs:
            r = self.order(c, **POSTCODE)
        self.assert_not_sent(r)
        self.assertEqual(c.seen, [])
        self.assert_safe_log(logs.output)

    def test_an_unusable_lock_directory_sends_nothing(self):
        client = FakeClient(epd=epd_success(_title()), oc1=oc1_success())
        with mock.patch.object(s, "_lock_dir", return_value=str(self.tmp / "missing")), \
                self.assertLogs(s.logger, "WARNING"):
            r = self.order(client, **POSTCODE)
        self.assert_not_sent(r)
        self.assertEqual((client.epd_calls, client.oc1_calls), ([], []))

    def test_an_epd_poll_whose_marker_cannot_be_written_sends_nothing(self):
        self.queued()
        c = _client_answering({})
        patch, calls = self.failing_writes({1})
        with patch, self.assertLogs(s.logger, "WARNING") as logs:
            r = s.poll("epd", f"{BASE}-EPD", "430142", client=c)
        self.assert_not_sent(r)
        self.assertEqual(c.seen, [])
        self.assertEqual(self.stored()["code"], "pending")          # the record is unchanged
        self.assertTrue(any("in_progress marker not stored (PermissionError); nothing sent" in m
                            for m in logs.output), logs.output)
        self.assert_safe_log(logs.output)

    def test_an_order_without_a_message_id_is_unchanged(self):
        r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1", message_id="")
        self.assertEqual(r["code"], "ok")

    # F10-b
    def test_a_final_result_that_cannot_be_stored_keeps_the_marker(self):
        for name, oc1 in {"ok": oc1_success(), "unknown": ValueError("x")}.items():
            with self.subTest(name):
                base = f"{BASE}{name}"
                patch, calls = self.failing_writes({2})
                with patch, self.assertLogs(s.logger, "WARNING") as logs:
                    r = self.order(FakeClient(oc1=oc1), title_number="TT1", message_id=base)
                self.assertEqual(r["code"], "ok" if name == "ok" else "transport")   # caller gets it
                self.assertEqual(calls[0], "in_progress")
                self.assertEqual(s.stored_result(base)["code"], "in_progress")     # marker stays
                errors = [m for m in logs.output if m.startswith("ERROR")]
                self.assertTrue(any(f"message id {base} (code {r['code']}) was NOT stored" in m
                                    for m in errors), logs.output)
                self.assert_safe_log(logs.output)
                self.assertTrue(cat_returns_stored_unchanged(s.stored_result(base)))

    def test_an_unexpected_error_whose_result_cannot_be_stored_keeps_the_marker(self):
        patch, calls = self.failing_writes({2})
        with patch, self.assertLogs(s.logger, "ERROR"), self.assertRaises(zlib.error):
            self.order(FakeClient(oc1=zlib.error("z")), title_number="TT1")
        self.assertEqual(self.stored()["code"], "in_progress")

    def test_a_poll_result_that_cannot_be_stored_keeps_the_marker(self):
        self.queued()
        patch, calls = self.failing_writes({2})                  # 1: marker, 2: final
        with patch, self.assertLogs(s.logger, "ERROR") as logs:
            r = s.poll("epd", f"{BASE}-EPD", "430142",
                       client=FakeClient(epd=epd_success(_title()), oc1=oc1_success()))
        self.assertEqual(r["code"], "ok")
        self.assertEqual(self.stored()["code"], "in_progress")
        self.assert_safe_log(logs.output)

    # F10-c and the missing record
    def test_an_unreadable_record_is_unknown(self):
        cases = {"not json": b"{not json", "empty": b"", "a list": b"[1, 2]", "null": b"null",
                 "binary": b"\x00\xff\xfe"}
        (self.tmp / "results").mkdir(exist_ok=True)
        for name, content in cases.items():
            with self.subTest(name):
                Path(s._result_path(BASE)).write_bytes(content)
                with self.assertLogs(s.logger, "WARNING") as logs:
                    got = self.stored()
                self.assertEqual((got["code"], got["stage"], got["error"]),
                                 ("transport", "unknown", s.MSG_STORED_UNREADABLE))
                self.assertTrue(cat_returns_stored_unchanged(got))
                self.assertNotIn("not json", "\n".join(logs.output))

    def test_a_missing_record_for_a_valid_id_is_unknown(self):
        got = self.stored("CAT-never-stored-1")
        self.assertEqual((got["code"], got["stage"], got["error"]),
                         ("transport", "unknown", s.MSG_NO_RECORD))
        self.assertTrue(cat_returns_stored_unchanged(got))
        self.assertNotIn(got["code"], CAT_NOTHING_BOUGHT)

    def test_a_deleted_record_after_an_order_is_unknown(self):
        self.order(FakeClient(oc1=oc1_success()), title_number="TT1")
        self.assertEqual(self.stored()["code"], "ok")
        Path(s._result_path(BASE)).unlink()                      # lost or deleted
        got = self.stored()
        self.assertEqual((got["code"], got["stage"], got["error"]),
                         ("transport", "unknown", s.MSG_NO_RECORD))
        self.assertTrue(s.is_outcome_unknown(got))
        self.assertTrue(cat_returns_stored_unchanged(got))

    def test_only_an_empty_or_malformed_id_is_not_found(self):
        for mid in ("", "   ", "bad id!", "../x", "x" * 47):
            with self.subTest(mid=mid):
                self.assertEqual(s.stored_result(mid)["code"], "not_found")

    # later polls of orders with no readable record
    def test_an_epd_poll_with_no_record_is_refused_and_sends_nothing(self):
        c = _client_answering({})
        r = s.poll("epd", f"{BASE}-EPD", "430142", client=c)
        self.assertEqual((r["code"], r["stage"], r["error"]), ("transport", "unknown", s.MSG_NO_RECORD))
        self.assertEqual(c.seen, [])
        self.assertFalse(Path(s._result_path(BASE)).exists())    # nothing written either

    def test_an_epd_poll_with_an_unreadable_record_is_refused_and_sends_nothing(self):
        (self.tmp / "results").mkdir(exist_ok=True)
        Path(s._result_path(BASE)).write_bytes(b"{broken")
        c = _client_answering({})
        with self.assertLogs(s.logger, "WARNING"):
            r = s.poll("epd", f"{BASE}-EPD", "430142", client=c)
        self.assertEqual((r["code"], r["stage"]), ("transport", "unknown"))
        self.assertEqual(c.seen, [])
        self.assertEqual(Path(s._result_path(BASE)).read_bytes(), b"{broken")   # left as found

    def test_collecting_an_order_with_no_record_still_collects(self):
        # A collect orders nothing; HMLR's own answer is stored.
        client = FakeClient(oc1=oc1_success())
        r = s.poll("oc1", f"{BASE}-OC1", "430142", title_number="TT1", client=client)
        self.assertEqual(r["code"], "ok")
        self.assertEqual(self.stored()["code"], "ok")

    def test_an_order_after_a_lost_record_is_still_an_order(self):
        # order() never reads the record (Q14, unchanged): CAT's own Order button,
        # held while its order is unknown, is what prevents a second order.
        r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1")
        self.assertEqual(r["code"], "ok")


# ── 3b-2: the title plan missing from a successful order ─────────────────────
class TitlePlanMissingTests(_GatewayCase):

    def test_register_and_plan_ordered_register_only_returned_is_ok_with_an_error(self):
        r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1", order_title_plan=True)
        self.assertEqual((r["code"], r["stage"]), ("ok", "oc1"))
        self.assertEqual(r["error"], s.MSG_TITLE_PLAN_MISSING)
        self.assertTrue(r["register_url"])
        self.assertEqual(self.stored()["error"], s.MSG_TITLE_PLAN_MISSING)
        self.assertNotIn(r["code"], CAT_NOTHING_BOUGHT)

    def test_plan_only_ordered_and_not_returned_is_ok_with_its_own_error(self):
        r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1",
                       order_register=False, order_title_plan=True)
        self.assertEqual(r["code"], "ok")
        self.assertEqual(r["error"], s.MSG_TITLE_PLAN_ONLY_MISSING)

    def test_both_returned_or_plan_not_ordered_has_no_error(self):
        both = dict(oc1_success())
        both["documents"] = [{"name": "register.pdf", "content": b"%PDF r"},
                             {"name": "title_plan.pdf", "content": b"%PDF p"}]
        r = self.order(FakeClient(oc1=both), title_number="TT1", order_title_plan=True)
        self.assertEqual((r["code"], r["error"]), ("ok", None))
        r = self.order(FakeClient(oc1=oc1_success()), title_number="TT1")
        self.assertEqual((r["code"], r["error"]), ("ok", None))

    def test_the_messages_never_say_nothing_was_bought(self):
        for msg in (s.MSG_TITLE_PLAN_MISSING, s.MSG_TITLE_PLAN_ONLY_MISSING, s.MSG_OUTCOME_UNKNOWN):
            for phrase in ("nothing was ordered", "not charged", "was not placed", "never placed"):
                self.assertNotIn(phrase, msg.lower())

    def test_a_register_ordered_and_missing_is_still_wrong_document(self):
        plan_only = dict(oc1_success())
        plan_only["documents"] = [{"name": "title_plan.pdf", "content": b"%PDF p"}]
        r = self.order(FakeClient(oc1=plan_only), title_number="TT1")
        self.assertEqual(r["code"], "wrong_document")


# ── the busy reply is unchanged ──────────────────────────────────────────────
class BusyReplyTests(unittest.TestCase):

    def test_the_lock_busy_reply_is_still_unreachable_with_an_empty_stage(self):
        r = s._lock_unavailable_result("430142")
        self.assertEqual((r["code"], r["stage"]), ("unreachable", ""))

    def test_the_route_busy_reply_is_still_unreachable_with_an_empty_stage(self):
        from app.core.concurrency import CapacityBusy
        from app.scrapers import service as route
        r = route._lr_bg_busy("430142", CapacityBusy("api", "waiting_room_full", 0.0, job_kind="api"))
        self.assertEqual((r["code"], r["stage"]), ("unreachable", ""))


if __name__ == "__main__":
    unittest.main()
