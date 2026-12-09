from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import List, Optional


@dataclass
class NearbySales:
    """
    Fallback when PropertyData has no estimate: recent sold prices of nearby properties
    of the same type (/sold-prices). Local evidence, NOT a valuation of the property.
    """
    property_type: str = ""                     # PropertyData filter, e.g. "terraced_house"; "" = all types
    label: str = ""                             # "Terraced houses"
    postcode: str = ""
    sales_analysed: Optional[int] = None        # the nearest N sales PropertyData used
    date_earliest: str = ""                     # "10 Jun 2025"
    date_latest: str = ""
    average: str = ""                           # "£247,050"
    average_value: Optional[int] = None
    range: str = ""                             # "£155,000 - £310,000" (middle 80% of the sales)
    range_low: Optional[int] = None
    range_high: Optional[int] = None
    sales: List[dict] = field(default_factory=list)  # [{date, address, price, price_value, bedrooms, tenure}]


@dataclass
class PropertyValuation:
    """
    One property's PropertyData valuation (/property): estimate and sale history.
    Always returned; check `success` (or `error`) before using the figures.
    Field names follow RightmoveResult where the meaning is the same.
    """
    scraped_at: str = ""                        # when PropertyData answered (kept when served from cache)
    query_address: str = ""
    postcode: str = ""

    uprn: str = ""
    matched_address: str = ""

    # PropertyData gives a confidence rating ("high", ...), not a range
    estimate: str = ""                          # "£250,000"
    estimate_value: Optional[int] = None        # 250000
    confidence: str = ""                        # "high"

    last_sold: str = ""                         # "22 Sep 2021"
    last_sold_price: Optional[int] = None       # 220000
    change_since_last_sold: str = ""            # "+£30,000"
    change_since_last_sold_pct: str = ""        # "+13.6%"
    sale_history: List[dict] = field(default_factory=list)   # [{date, price, price_value}], newest first

    # When the address matches several properties: pick one and search again by `uprn`
    candidates: List[dict] = field(default_factory=list)     # [{uprn, address}]

    # Only when there is no estimate (error_code "no_estimate"): nearby sales of the same type
    nearby_sales: Optional[NearbySales] = None

    # Evidence image of this result (see evidence.py), uploaded to S3
    screenshot_url: Optional[str] = None
    error: Optional[str] = None
    error_code: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.error is None and self.estimate_value is not None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["success"] = self.success
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)
