from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import List, Optional


@dataclass
class SaleRecord:
    """One row of the 'Property sale history' table (HM Land Registry data)."""
    date: str = ""                       # "22 Sep 2021"
    price: str = ""                      # "£220,000"
    price_value: Optional[int] = None    # 220000
    property_type: str = ""              # "Detached"
    tenure: str = ""                     # "Freehold"


@dataclass
class RightmoveResult:
    """
    Result of one Rightmove instant-valuation lookup.
    Always returned; check `success` (or `error`) before using the figures.
    """
    scraped_at: str = ""
    query_address: str = ""
    postcode: str = ""

    # The address Rightmove listed for the postcode that we matched to the query
    matched_address: str = ""
    details_url: str = ""

    # Rightmove estimate card
    estimate: str = ""                        # "£250,000"
    estimate_value: Optional[int] = None      # 250000
    estimate_range: str = ""                  # "£230k - £270k"
    estimate_low: Optional[int] = None        # 230000
    estimate_high: Optional[int] = None       # 270000
    estimate_updated: str = ""                # "01 Nov 2026"
    last_sold: str = ""                       # "September 2021"
    change_since_last_sold: str = ""          # "+£30k"
    change_since_last_sold_pct: str = ""      # "+13.6%"
    change_vs_last_month: str = ""            # "-£5k"
    change_vs_last_month_pct: str = ""        # "-1.96%"

    sale_history: List[dict] = field(default_factory=list)

    # When the address could not be matched: every address Rightmove offered
    candidates: List[str] = field(default_factory=list)

    proxy_used: Optional[str] = None          # "host:port", or None for direct
    screenshot_url: Optional[str] = None
    debug_html_path: Optional[str] = None     # saved page when parsing failed
    error: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.error is None and bool(self.estimate)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["success"] = self.success
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)
