"""An IDU REST v1 `Report` -> the canonical dict `normalise.to_idu_result` takes.

The canonical dict uses the browser scraper's field names, which are what CAT
reads (case_assesment/platform/scrapers.py :: run_idu):

  summary_items  one {category, label, status} per check. CAT finds a check by
                 a word in its label ("Electoral Roll", "Tracesmart Register",
                 "Telephone Directory", "Credit Active", "DOB Verification",
                 "PEP" / "Sanction", "Mortality", "Gone Away", "CCJ",
                 "Insolvency"), so the labels here keep those words and no
                 other label contains them (CAT's "Register" fallback would
                 match the first label that has it).
                 status: "pass" | "alert" | "not_checked". A check whose
                 section is missing from the report was not run: no item, so
                 CAT shows it as not checked.
  pep_entries    one per PEP / sanction source; sanction_result as the scraper
                 writes it ("N match(es): name (reason); ..." / "No matches found")
  address_detail, dob_verification, credit_active, mortality, gone_away,
  ccj, insolvency, company_director
                 {label: value} sections, as the scraper's are.
                 company_director is {} when there is no appointment (CAT
                 reads any value in it as a match).
  search_id      the report id; verdict / score: the scorecard's assessment
                 (blank without a scorecard); date_of_search: created_at.
  problems       NOT an IDUResult field: why the result cannot be relied on in
                 full -- the provider's annotations ("Data provider failed"),
                 or a check that was asked for but is missing. service.py
                 turns these into an error, so CAT does not read a partial
                 search as a clean one.
  no_match       NOT an IDUResult field: True when none of the requested checks
                 came back (IDU did not match the details to one person);
                 service.py answers code "no_match".

How each check is read (spec: ReportAttributes and each action's result):

  Address Verified    address_verification.verified            pass / alert
  Electoral Roll      attributes.address_current_er or _historic_er
  Tracesmart Register attributes.address_tracesmart_register
  Telephone Directory attributes.address_telephone_directory
  DOB Verification    dob_verification.matched
  Credit Active       credit_active.matched
  Mortality           death_screening.matched                  alert / pass
  Gone Away           address_verification.gone_away, or attributes
                      .address_gone_away_high / _very_high
  PEP & Sanctions     pep_screening.matched or sanction_screening.matched
  CCJ                 ccj_screening.matched or attributes.ccj
  Insolvency          insolvency_screening.matched or attributes.insolvency
  Company Director    company_officer_screening.matched

⚠️ To be confirmed against the browser scraper on the same people before CAT
is switched to the API: the "pass" polarity of the address checks (whether
IDU's own screen shows a missing electoral roll record red, as here).
"""
from __future__ import annotations

from typing import Any, Optional

from .client import IDUApiError

#: action name -> the report section it fills (spec: Report).
SECTIONS = {
    "address-verification": "address_verification",
    "ccj-screening": "ccj_screening",
    "company-officer-screening": "company_officer_screening",
    "credit-active": "credit_active",
    "death-screening": "death_screening",
    "dob-verification": "dob_verification",
    "insolvency-screening": "insolvency_screening",
    "pep-screening": "pep_screening",
    "sanction-screening": "sanction_screening",
}
NO_MATCHES = "No matches found"


def _malformed(where: str, expected: str, value: Any) -> IDUApiError:
    return IDUApiError(f"IDU API report is malformed: '{where}' should be {expected}, "
                       f"got {type(value).__name__}", code="malformed")


def _section(report: dict, name: str) -> Optional[dict]:
    value = report.get(name)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _malformed(name, "an object", value)
    return value


def _matched(section: dict, name: str) -> bool:
    """`matched`, which every screening result has: required, as reading a
    missing one as False could pass a hit as clear."""
    value = section.get("matched")
    if not isinstance(value, bool):
        raise _malformed(f"{name}.matched", "true or false", value)
    return value


def _sources(section: dict, name: str) -> list:
    value = section.get("sources")
    if value is None:
        return []
    if not isinstance(value, list):
        raise _malformed(f"{name}.sources", "a list", value)
    for i, src in enumerate(value):
        if not isinstance(src, dict):
            raise _malformed(f"{name}.sources[{i}]", "an object", src)
    return value


def _flag(attributes: dict, *names: str) -> bool:
    return any(attributes.get(n) is True for n in names)


def _yes(value: Any) -> str:
    return "Yes" if value is True else "No" if value is False else ""


def _text(*parts: Any, sep: str = " ") -> str:
    return sep.join(str(p).strip() for p in parts if p not in (None, "") and str(p).strip())


def _address_line(address: Any) -> str:
    if not isinstance(address, dict):
        return ""
    return _text(*(address.get(f"address{i}") for i in range(1, 6)), address.get("postcode"),
                 sep=", ")


def _names(items: Any) -> list:
    if not isinstance(items, list):
        return []
    return [str(i.get("name")).strip() for i in items
            if isinstance(i, dict) and i.get("name") not in (None, "")]


def _person(src: dict) -> str:
    return _text(src.get("forename"), src.get("middlename"), src.get("surname"))


def _item(category: str, label: str, ok: bool, polarity: str) -> dict:
    """polarity "pass": found -> pass; "alert": found -> alert."""
    if polarity == "pass":
        status = "pass" if ok else "alert"
    else:
        status = "alert" if ok else "pass"
    return {"category": category, "label": label, "status": status}


def _pep_entry(src: dict, list_type: str) -> dict:
    position = ", ".join(_names(src.get("categories")))
    if src.get("level"):
        position = _text(position, f"({src['level']})")
    return {
        "match_score": "" if src.get("entity_score") is None else str(src["entity_score"]),
        "name": _person(src),
        "aliases": _names(src.get("aliases")),
        "last_updated": src.get("date_updated") or src.get("date_listed") or "",
        "addresses": [],
        "country": ", ".join(_names(src.get("countries"))),
        "position": position,
        "reason": src.get("reason") or "",
        "list_type": list_type,
    }


def report_to_canonical(report: dict, requested: tuple = ()) -> dict:
    """Map a COMPLETE report. `requested`: the actions sent inline (empty for a
    report type), so a check that was asked for but is missing is a problem."""
    if not isinstance(report, dict):
        raise _malformed("data", "an object", report)
    attributes = report.get("attributes") or {}
    if not isinstance(attributes, dict):
        raise _malformed("attributes", "an object", attributes)
    assessment = report.get("assessment") or {}
    if not isinstance(assessment, dict):
        raise _malformed("assessment", "an object", assessment)

    problems = [f"a data provider failed: {m}" for m in _annotation_messages(report)]
    expected = [a for a in requested if a in SECTIONS]
    missing = [a for a in expected if report.get(SECTIONS[a]) is None]
    # "If the IDU service can confidently match the provided PII to a single
    # individual, the requested Report Actions will be run" (portal, "How the
    # IDU REST service works"): none back at all = the person was not matched.
    no_match = bool(expected) and len(missing) == len(expected)
    if no_match:
        problems.append("none of the checks ran, which IDU does when it cannot match the "
                        "details given to a single person: check the name, date of birth "
                        "and address")
    else:
        problems += [f"the {a} check was asked for but is missing from the report"
                     for a in missing]
    # Batch 3 (§C.15.9, 3c-2): with a report type nothing is "requested", so a
    # report holding none of the checks at all would read as clear. Everything
    # else in it is still mapped and returned; only the code becomes incomplete.
    if not expected and all(report.get(key) is None for key in SECTIONS.values()):
        problems.append("the report contains none of the checks")

    out: dict = {
        "search_id": str(report.get("id") or ""),
        "verdict": assessment.get("result") or "",
        "score": "" if assessment.get("score") is None else str(assessment.get("score")),
        "date_of_search": report.get("created_at") or "",
        "summary_items": [],
        "problems": problems,
        "no_match": no_match,
    }
    items = out["summary_items"]

    # -- Address / identity ---------------------------------------------------
    av = _section(report, "address_verification")
    if av is not None:
        verified = av.get("verified") is True
        gone_away = av.get("gone_away") is True or _flag(
            attributes, "address_gone_away_high", "address_gone_away_very_high")
        items += [
            _item("Address/Identity", "Address Verified", verified, "pass"),
            _item("Address/Identity", "Electoral Roll",
                  _flag(attributes, "address_current_er", "address_historic_er"), "pass"),
            _item("Address/Identity", "Tracesmart Register",
                  _flag(attributes, "address_tracesmart_register"), "pass"),
            _item("Address/Identity", "Telephone Directory",
                  _flag(attributes, "address_telephone_directory"), "pass"),
            _item("Alerts", "Gone Away", gone_away, "alert"),
        ]
        sources = _sources(av, "address_verification")
        telephones = av.get("telephones") if isinstance(av.get("telephones"), list) else []
        out["address_detail"] = {k: v for k, v in {
            "Address": _address_line(av.get("address")),
            "Verified": _yes(av.get("verified")),
            "Address Found": _yes(av.get("address_found")),
            "First Seen": av.get("date_first_seen") or "",
            "Last Seen": av.get("date_last_seen") or "",
            "Sources": [_text(s.get("description") or s.get("source"),
                              f"({s['recency']})" if s.get("recency") else "") for s in sources],
            "Telephones": [_text(t.get("landline_name"), t.get("landline_number"), sep=": ")
                           for t in telephones if isinstance(t, dict)],
        }.items() if v not in ("", [], None)}
        out["gone_away"] = {
            "Gone Away": _yes(av.get("gone_away")),
            "High Probability": _yes(attributes.get("address_gone_away_high")),
            "Very High Probability": _yes(attributes.get("address_gone_away_very_high")),
        }

    dob = _section(report, "dob_verification")
    if dob is not None:
        matched = _matched(dob, "dob_verification")
        items.append(_item("Address/Identity", "DOB Verification", matched, "pass"))
        sources = _sources(dob, "dob_verification")
        out["dob_verification"] = {
            "DOB Verified": _yes(matched),
            "DOB Count": attributes.get("dob_count", ""),
            "Sources": [_text(s.get("source"), s.get("matched_dob"),
                              f"x{s['dob_count']}" if s.get("dob_count") else "") for s in sources],
        }

    credit = _section(report, "credit_active")
    if credit is not None:
        matched = _matched(credit, "credit_active")
        items.append(_item("Financial", "Credit Active", matched, "pass"))
        out["credit_active"] = {
            "Credit Active": _yes(matched),
            "Lenders": attributes.get("credit_lenders", ""),
            "Sources": [_text(s.get("source"),
                              f"{s['accounts']} account(s)" if s.get("accounts") is not None else "",
                              f"{s['lenders']} lender(s)" if s.get("lenders") is not None else "",
                              sep=", ")
                        for s in _sources(credit, "credit_active")],
        }

    # -- Alerts ---------------------------------------------------------------
    death = _section(report, "death_screening")
    if death is not None:
        matched = _matched(death, "death_screening") or _flag(
            attributes, "death_ddri", "death_gro", "death_halo")
        items.append(_item("Alerts", "Mortality", matched, "alert"))
        records = [_text(s.get("source"), _person(s), s.get("date_of_death"), s.get("reference"),
                         sep=" | ") for s in _sources(death, "death_screening")]
        out["mortality"] = {"Death Records": records or
                            ("Match found (no details given)" if matched else NO_MATCHES)}

    pep = _section(report, "pep_screening")
    sanction = _section(report, "sanction_screening")
    entries = []
    if pep is not None:
        entries += [_pep_entry(s, "pep") for s in _sources(pep, "pep_screening")]
    if sanction is not None:
        entries += [_pep_entry(s, "sanction") for s in _sources(sanction, "sanction_screening")]
    if pep is not None or sanction is not None:
        hit = (pep is not None and _matched(pep, "pep_screening")) or \
              (sanction is not None and _matched(sanction, "sanction_screening")) or \
              _flag(attributes, "pep", "sanction")
        if hit:
            status = "alert"
        elif pep is not None and sanction is not None:
            status = "pass"
        else:
            status = "not_checked"   # only one of the two lists was screened
        items.append({"category": "Alerts", "label": "PEP & Sanctions", "status": status})
    out["pep_entries"] = entries
    if sanction is not None:
        sanctions = [e for e in entries if e["list_type"] == "sanction"]
        if sanctions:
            out["sanction_result"] = f"{len(sanctions)} match(es): " + "; ".join(
                (e["name"] or "unnamed") + (f" ({e['reason']})" if e["reason"] else "")
                for e in sanctions)
        elif _matched(sanction, "sanction_screening"):
            out["sanction_result"] = "Match found (no details given)"
        else:
            out["sanction_result"] = NO_MATCHES

    # -- Financial ------------------------------------------------------------
    ccj = _section(report, "ccj_screening")
    if ccj is not None:
        matched = _matched(ccj, "ccj_screening") or _flag(attributes, "ccj")
        items.append(_item("Financial", "CCJ", matched, "alert"))
        judgments = [_text(s.get("source"), s.get("court_name"), s.get("case_number"),
                           s.get("start_date"),
                           _text(s.get("amount_currency"), s.get("amount")),
                           "satisfied" if s.get("satisfied") else "",
                           "revoked" if s.get("revoked") else "", sep=" | ")
                     for s in _sources(ccj, "ccj_screening")]
        out["ccj"] = ({"Judgments": judgments,
                       "Total": _text(ccj.get("amount_currency"), ccj.get("amount_total"))}
                      if matched else {"CCJ": NO_MATCHES})

    insolvency = _section(report, "insolvency_screening")
    if insolvency is not None:
        matched = _matched(insolvency, "insolvency_screening") or _flag(attributes, "insolvency")
        items.append(_item("Financial", "Insolvency", matched, "alert"))
        records = [_text(s.get("source"), s.get("case_number"), s.get("status"),
                         s.get("start_date"), s.get("end_date"), sep=" | ")
                   for s in _sources(insolvency, "insolvency_screening")]
        out["insolvency"] = {"Records": records} if matched else {"Insolvency": NO_MATCHES}

    officer = _section(report, "company_officer_screening")
    if officer is not None:
        matched = _matched(officer, "company_officer_screening")
        items.append(_item("Financial", "Company Director", matched, "alert"))
        if matched:
            companies = []
            for s in _sources(officer, "company_officer_screening"):
                roles = [_text(a.get("role"), a.get("appointment_date"),
                               "resigned " + str(a.get("resignation_date") or "")
                               if a.get("resigned") else "")
                         for a in (s.get("appointments") or []) if isinstance(a, dict)]
                companies.append(_text(s.get("company_name"), s.get("company_number"),
                                       s.get("status"), "; ".join(r for r in roles if r),
                                       sep=" | "))
            out["company_director"] = {
                "Companies": companies or ["Appointment found (no details given)"],
                "Active Appointments": officer.get("active_appointment_count", ""),
                "Resigned Appointments": officer.get("resigned_appointment_count", ""),
            }
        else:
            out["company_director"] = {}

    for name in ("address_detail", "dob_verification", "credit_active", "mortality", "ccj",
                 "insolvency", "company_director"):
        section = out.get(name)
        if section:
            out[name] = {k: v for k, v in section.items() if v not in ("", [], None)} \
                or ({} if name == "company_director" else section)
    return out


def _annotation_messages(report: dict) -> list:
    notes = report.get("annotations") or []
    if not isinstance(notes, list):
        raise _malformed("annotations", "a list", notes)
    out = []
    for n in notes:
        text = n.get("message") if isinstance(n, dict) else n
        if text:
            out.append(str(text))
    return out
