from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import ClassVar, Optional
import json


@dataclass
class EiirQuery:
    """Input for a single Individual Insolvency Register lookup."""
    forename: str = ""
    surname: str = ""
    dob: str = ""  # ISO date "YYYY-MM-DD" or any common UK format; normalised internally
    follow_details: bool = True  # If True, click into each result and parse the detail page


@dataclass
class EiirRecord:
    """One row returned from the EIIR search results, optionally enriched with detail-page fields."""
    name: str = ""
    insolvency_type: str = ""
    court: str = ""
    case_number: str = ""
    date_of_order: str = ""
    status: str = ""
    detail_url: str = ""
    # Detail-page extras (populated when follow_details=True)
    date_of_birth: str = ""
    last_known_address: str = ""
    insolvency_practitioner: str = ""
    detail_fields: dict = field(default_factory=dict)  # catch-all for any other dt/dd pairs


@dataclass
class EiirResult:
    """
    Full result for one EIIR search.
    Always returned — check .success before consuming .records.
    Backend-ready: call .to_dict() or .to_json().

    When a `dob` is supplied on the query, `matched_records` contains only
    records whose detail-page DOB matches the input, `in_iva` is True iff at
    least one matched record's insolvency type is an Individual Voluntary
    Arrangement, and `verdict` is one of:
      - "currently_in_iva"
      - "in_other_insolvency"   (matched on name+DOB, but type is not IVA)
      - "not_on_register"       (no name+DOB match)
      - "no_dob_provided"       (DOB-less search; records list returned without verdict)

    The register lists 10 results a page; pages are read until the last one
    or until `PAGE_TIME_BUDGET_SECONDS` (45s) from the start of the search.
    `total_records` is the register's own count, `pages_read` how many pages
    were read, and `truncated` is True when more results existed than were
    read (out of time, or a later page failed to load). With a `dob` and no
    match, unread pages also set `error`: never a "not on the register".
    So does a match whose case page did not open (its type is unknown).
    """
    search_term: str = ""
    forename: str = ""
    surname: str = ""
    dob: str = ""
    scraped_at: str = ""
    records: list[EiirRecord] = field(default_factory=list)
    matched_records: list[EiirRecord] = field(default_factory=list)
    in_iva: bool = False
    verdict: str = ""
    total_records: Optional[int] = None
    pages_read: int = 0
    truncated: bool = False
    screenshot_url: Optional[str] = None
    error: Optional[str] = None

    #: Why the register would not take the search ("error page" or "no page"), for
    #: `turns.py`. Not a field: never in `to_dict()`, so never in the response.
    refused: ClassVar[str] = ""

    @property
    def success(self) -> bool:
        # A completed search with zero records is a genuine "not on
        # register" result, not a failure — don't require len(records) > 0.
        return self.error is None

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)
