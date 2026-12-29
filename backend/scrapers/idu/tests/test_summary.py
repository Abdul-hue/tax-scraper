"""The summary statuses, their labels and the date of search (QA report of
2026-12-28), offline.

The statuses, labels and "No matches found" values are those of stored real
results. The markup is built from the selectors the parser reads, not from a
saved page.

Run from backend/:
    pytest scrapers/idu/tests/test_summary.py -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import parser  # noqa: E402

NO = "No matches found"
BODIES = {"Mortality": "res-mortality-body", "Gone Away": "res-goneaway-body", "CCJ": "res-ccj-body",
          "Insolvency": "res-insolvency-body", "Company Director": "res-companydirector-body"}


def _row(label, value):
    return (f'<div class="res-profile-row"><div class="res-profile-item">{label}:</div>'
            f'<div class="res-profile-val-norm">{value}</div></div>')


def _button(label, colour, icon):
    return f'<div class="button-30px-{colour}">{label} <span>{icon}</span></div>'


def _page(details=None, alerts=(), pep=NO, sanction=NO, head=""):
    details = {**{name: _row("Match Type", NO) for name in BODIES}, **(details or {})}

    def button(name):
        return _button(name, "red", "!") if name in alerts else _button(name, "pink", "x")
    sections = "".join(f'<div id="{BODIES[n]}">{html}</div>' for n, html in details.items() if html is not None)
    return BeautifulSoup(
        head
        + '<div class="res-summary-column-left">' + _button("Electoral Roll", "pink", "x")
        + _button("DOB Verification", "green", "✔") + '</div>'
        + '<div class="res-summary-column-middle">'
        + "".join(map(button, ("PEP &amp; Sanction", "Mortality", "Gone Away"))) + '</div>'
        + '<div class="res-summary-column-right">'
        + "".join(map(button, ("CCJ", "Insolvency", "Company Director"))) + '</div>'
        + sections
        + f'<div id="res-sanction-body"><div>PEP</div>{_row("WorldCompliance", pep)}'
          f'<div>Sanction List</div>{_row("WorldCompliance", sanction)}</div>', "lxml")


def _statuses(soup):
    return {i.label: i.status for i in parser.mark_clean_checks(soup, parser.parse_summary_table(soup))}


class SummaryTests(unittest.TestCase):
    def test_checks_that_ran_and_found_nothing_pass(self):
        self.assertEqual(_statuses(_page()), {
            "Electoral Roll": "not_checked",        # not found is not verified: never a pass
            "DOB Verification": "pass", "PEP & Sanction": "pass", "Mortality": "pass", "Gone Away": "pass",
            "CCJ": "pass", "Insolvency": "pass", "Company Director": "pass"})

    def test_an_alert_stays_an_alert(self):
        got = _statuses(_page(alerts=("CCJ", "PEP &amp; Sanction")))
        self.assertEqual((got["CCJ"], got["PEP & Sanction"]), ("alert", "alert"))

    def test_without_a_plain_no_match_it_stays_not_checked(self):
        for name in BODIES:
            for detail in (None, "", _row("Match Type", ""), _row("Status", "Service unavailable"),
                           _row("Match Type", NO) + _row("Name", "A Record")):
                with self.subTest(name=name, detail=detail):
                    self.assertEqual(_statuses(_page({name: detail}))[name], "not_checked")

    def test_pep_needs_both_lists_clean(self):
        for lists in ({"pep": "Unavailable"}, {"sanction": "Unavailable"}, {"pep": ""}, {"sanction": ""}):
            with self.subTest(lists=lists):
                self.assertEqual(_statuses(_page(**lists))["PEP & Sanction"], "not_checked")

    def test_only_the_icon_is_taken_off_a_label(self):
        soup = BeautifulSoup('<div class="res-summary-column-left"><div>Tax x</div><div>Telex</div></div>', "lxml")
        self.assertEqual([i.label for i in parser.parse_summary_table(soup)], ["Tax", "Telex"])


class DateOfSearchTests(unittest.TestCase):
    def test_read_whatever_the_markup(self):
        for head in ("<p>Date of Search: 28/12/2026 13:54</p>",
                     "<table><tr><td>Date of Search</td><td>28/12/2026\n 13:54</td></tr></table>",
                     "<div><b>Date of Search</b><span>:</span> <i>28/12/2026</i> <i>13:54</i></div>"):
            with self.subTest(head=head):
                self.assertEqual(parser.parse_date_of_search(_page(head=head)), "28/12/2026 13:54")

    def test_blank_when_the_page_has_none(self):
        self.assertEqual(parser.parse_date_of_search(_page()), "")

    def test_another_searchs_date_is_never_used(self):
        head = '<div id="res-searchactivity-body">Date of Search: 01/02/2020 09:00</div>'
        self.assertEqual(parser.parse_date_of_search(_page(head=head)), "")


if __name__ == "__main__":
    unittest.main()
