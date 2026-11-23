"""
EIIR field mapping against the live page layout (Nov 2026) — no network.

The fixtures copy the STRUCTURE of the register's real results and case pages
(labels, order, sections — captured 2026-11-23) with made-up people. They pin
three mislabelled fields CAT showed on the panel and drafter:

  * the results table's "Birth date" was filed as `date_of_order`, so a DOB
    showed as an IVA's order date;
  * `last_known_address` was overwritten by the IP firm's / Insolvency Service
    office's "Address" further down the page;
  * `case_number` held "Case name" (IVAs) or the "Case description" paragraph
    (bankruptcies / DROs).

Run from backend/:
    python -m unittest scrapers.eiir.tests.test_parser_fields -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.eiir.parser import (                                 # noqa: E402
    extract_key_fields, parse_detail, parse_results,
)


def _row(label: str, value: str = "") -> str:
    dd = f'<dd class="govuk-summary-list__value">{value}</dd>'
    return (f'<div class="govuk-summary-list__row"><dt class="govuk-summary-list__key">'
            f'{label}</dt>{dd}</div>')


def _dl(*rows: str) -> str:
    return f'<dl class="govuk-summary-list govuk-summary-list--no-border">{"".join(rows)}</dl>'


def _page(*dls: str) -> str:
    return f"<html><body><main>{''.join(dls)}</main></body></html>"


PERSON = _dl(
    _row("Surname", "Example"), _row("Forename(s)", "Jane"), _row("Title", "Ms"),
    _row("Gender", "Female"), _row("Occupation", "Employed"),
    _row("Date of birth", "14/03/1985"),
    _row("Last known address", "1 Test Street, Testtown, United Kingdom<br>TT1 1TT"),
    _row("This person may also be known as"),
)

IS_OFFICE = _dl(
    _row("Insolvency Service office", "Personal Insolvency"), _row("Contact", "Enquiry Desk"),
    _row("Address", "The Insolvency Service, Met Office, Fitzroy Road, Exeter"),
    _row("Postcode", "EX1 3PB"), _row("Telephone", "0300 678 0016"),
)

IVA_PAGE = _page(
    PERSON,
    _dl(_row("Case name", "Jane Example - Individual Voluntary Arrangement"),
        _row("Type", "Individual Voluntary Arrangement"),
        _row("Arrangement date", "12/02/2026"), _row("Status", "Current"),
        _row("Notification date", "24/02/2026")),
    _dl(_row("Main insolvency practitioner", "Pat Practitioner"), _row("Firm", "IP FIRM LIMITED"),
        _row("Address", "IP Firm House, Grantham, United Kingdom<br>NG31 0EA"),
        _row("Telephone", "0800 000 0000")),
    IS_OFFICE,
)

BANKRUPTCY_PAGE = _page(
    PERSON,
    _dl(_row("Case name", "Jane Example - Bankruptcy"), _row("Type", "Bankruptcy"),
        _row("Court", "Office of the Adjudicator"), _row("Number", "5179174"),
        _row("Year", "2026"), _row("Order date", "22/01/2026"),
        _row("Status", "Currently Bankrupt : Automatic Discharge will be 22/01/2027"),
        _row("Case description", "Jane Example, Employed, of 1 Test Street, Testtown, TT1 1TT")),
    IS_OFFICE,
)

DRO_PAGE = _page(
    PERSON,
    _dl(_row("Case name", "Jane Example"), _row("Type", "Debt Relief Order"),
        _row("Number", "DRO7000001"), _row("Year", "2026"), _row("Order date", "01/07/2026"),
        _row("Status", "Currently Subject To Debt Relief Order"),
        _row("Case description", "Jane Example, Employed of 1 Test Street, Testtown")),
    IS_OFFICE,
)

RESULTS_PAGE = """
<html><body><main>
<table class="govuk-table">
  <thead><tr><th>Name</th><th>Birth date</th><th>Trading details</th><th>Postcode</th></tr></thead>
  <tbody>
    <tr><td><a href="/eiir/case-details/1">Jane Example</a></td><td>14/03/1985</td><td></td><td>TT1 1TT</td></tr>
  </tbody>
</table>
</main></body></html>
"""

ADDRESS = "1 Test Street, Testtown, United Kingdom TT1 1TT"


class CaseFields(unittest.TestCase):

    def fields(self, html: str) -> dict:
        return extract_key_fields(parse_detail(html))

    def test_iva(self):
        f = self.fields(IVA_PAGE)
        self.assertEqual(f["dob"], "1985-03-14")
        self.assertEqual(f["last_known_address"], ADDRESS)
        self.assertEqual(f["insolvency_type"], "Individual Voluntary Arrangement")
        self.assertEqual(f["date_of_order"], "12/02/2026")   # Arrangement, not Notification
        self.assertEqual(f["case_number"], "")               # the register gives IVAs none
        self.assertEqual(f["status"], "Current")
        self.assertEqual(f["insolvency_practitioner"], "Pat Practitioner")
        self.assertEqual(f["court"], "")

    def test_bankruptcy(self):
        f = self.fields(BANKRUPTCY_PAGE)
        self.assertEqual(f["last_known_address"], ADDRESS)
        self.assertEqual(f["insolvency_type"], "Bankruptcy")
        self.assertEqual(f["court"], "Office of the Adjudicator")
        self.assertEqual(f["case_number"], "5179174")         # not the Case description
        self.assertEqual(f["date_of_order"], "22/01/2026")
        self.assertTrue(f["status"].startswith("Currently Bankrupt"))

    def test_dro(self):
        f = self.fields(DRO_PAGE)
        self.assertEqual(f["last_known_address"], ADDRESS)
        self.assertEqual(f["insolvency_type"], "Debt Relief Order")
        self.assertEqual(f["case_number"], "DRO7000001")
        self.assertEqual(f["date_of_order"], "01/07/2026")
        self.assertEqual(f["court"], "")


class ResultsTable(unittest.TestCase):

    def test_birth_date_is_dob_not_order_date(self):
        [rec] = parse_results(RESULTS_PAGE)
        self.assertEqual(rec.name, "Jane Example")
        self.assertEqual(rec.date_of_birth, "1985-03-14")
        self.assertEqual(rec.date_of_order, "")
        self.assertTrue(rec.detail_url.endswith("/eiir/case-details/1"))

    def test_no_date_of_birth_found_is_blank(self):
        [rec] = parse_results(RESULTS_PAGE.replace("14/03/1985", "No Date of Birth Found"))
        self.assertEqual(rec.date_of_birth, "")
        self.assertEqual(rec.date_of_order, "")


if __name__ == "__main__":
    unittest.main()
