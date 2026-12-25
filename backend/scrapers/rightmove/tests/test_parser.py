"""
Parser tests. The fixtures are the visible text of Rightmove's valuation page
for 15 Coatham Vale, TS16 0RA (Nov 2026), in the two orders inner_text can
produce depending on how the estimate card's columns are laid out.
"""
from scrapers.rightmove.parser import (
    extract_postcode,
    match_address,
    money_to_int,
    parse_estimate,
    parse_sale_history,
)

COLUMN_ORDER = """Overview
Renovations
Market trends
Rightmove estimate
Updated: 01 Nov 2026
£250,000
Approx range
£230k - £270k
Since last sold: September 2021
+£30k (13.6%)
Compared to last month
-£5k (-1.96%)
Get email updates
Get a free in-person agent valuation
Choose your local expert for a valuation that is free, up to date and accurate.
Request a free agent valuation
Property sale history
Date sold\tPrice\tProperty\tTenure
22 Sep 2021
£220,000
Detached
Freehold
+21%
18 Apr 2007
£182,500
Detached
Freehold
+134%
21 Dec 2000
£78,000
Detached
Freehold
+19%
03 Jul 1998
£65,750
Detached
Freehold
Show less
House price data produced by the HM Land Registry. Last updated 24 November 2026
Previously for sale: June 2022 to July 2022
"""

ROW_ORDER = """Rightmove estimate
Updated: 01 Nov 2026
£250,000
Approx range\tSince last sold: September 2021\tCompared to last month
£230k - £270k\t+£30k (13.6%)\t−£5k (−1.96%)
Get email updates
Property sale history
Date sold\tPrice\tProperty\tTenure
22 Sep 2021\t£220,000\tDetached\tFreehold
+21%
18 Apr 2007\t£182,500\tSemi-Detached\tLeasehold
House price data produced by the HM Land Registry.
"""

OPTIONS = [
    "1, Coatham Vale, Stockton-on-tees TS16 0RA",
    "5, Coatham Vale, Stockton-on-tees TS16 0RA",
    "15, Coatham Vale, Stockton-on-tees TS16 0RA",
    "115, Coatham Vale, Stockton-on-tees TS16 0RA",
    "15a, Coatham Vale, Stockton-on-tees TS16 0RA",
    "23, Coatham Vale, Stockton-on-tees TS16 0RA",
]


def test_estimate_column_order():
    est = parse_estimate(COLUMN_ORDER)
    assert est == {
        "estimate": "£250,000",
        "estimate_value": 250000,
        "estimate_range": "£230k - £270k",
        "estimate_low": 230000,
        "estimate_high": 270000,
        "estimate_updated": "01 Nov 2026",
        "last_sold": "September 2021",
        "change_since_last_sold": "+£30k",
        "change_since_last_sold_pct": "+13.6%",
        "change_vs_last_month": "-£5k",
        "change_vs_last_month_pct": "-1.96%",
    }


def test_estimate_row_order_and_unicode_minus():
    est = parse_estimate(ROW_ORDER)
    assert est["estimate_value"] == 250000
    assert est["estimate_low"] == 230000 and est["estimate_high"] == 270000
    assert est["change_since_last_sold"] == "+£30k"
    assert est["change_vs_last_month"] == "-£5k"
    assert est["change_vs_last_month_pct"] == "-1.96%"


def test_no_estimate_shown():
    assert parse_estimate("Property sale history\n22 Sep 2021\n£220,000") == {}
    # The FAQ wording on the page must not count as an estimate
    assert parse_estimate("Our Rightmove estimate is calculated by machine learning models.") == {}


def test_sale_history_column_order():
    rows = parse_sale_history(COLUMN_ORDER)
    assert [(r.date, r.price_value, r.property_type, r.tenure) for r in rows] == [
        ("22 Sep 2021", 220000, "Detached", "Freehold"),
        ("18 Apr 2007", 182500, "Detached", "Freehold"),
        ("21 Dec 2000", 78000, "Detached", "Freehold"),
        ("03 Jul 1998", 65750, "Detached", "Freehold"),
    ]


def test_sale_history_row_order():
    rows = parse_sale_history(ROW_ORDER)
    assert [(r.date, r.price, r.property_type, r.tenure) for r in rows] == [
        ("22 Sep 2021", "£220,000", "Detached", "Freehold"),
        ("18 Apr 2007", "£182,500", "Semi-Detached", "Leasehold"),
    ]


def test_money_to_int():
    assert money_to_int("£250,000") == 250000
    assert money_to_int("£230k") == 230000
    assert money_to_int("-£5k") == -5000
    assert money_to_int("−£5k") == -5000
    assert money_to_int("£1.25m") == 1250000
    assert money_to_int("n/a") is None


def test_extract_postcode():
    assert extract_postcode("15 Coatham Vale, Stockton-On-Tees, Durham, TS16 0RA") == "TS16 0RA"
    assert extract_postcode("ts160ra") == "TS16 0RA"
    assert extract_postcode("SW1A 1AA") == "SW1A 1AA"
    assert extract_postcode("Coatham Vale") == ""


def test_match_address_full_query():
    assert match_address("15 Coatham Vale, Stockton-On-Tees, Durham, TS16 0RA", OPTIONS) == 2


def test_match_address_number_must_be_exact():
    assert match_address("115 Coatham Vale", OPTIONS) == 3
    assert match_address("15A Coatham Vale", OPTIONS) == 4
    assert match_address("16 Coatham Vale", OPTIONS) is None


def test_match_address_flats_and_names():
    opts = [
        "Flat 2, 10, High Street, York YO1 1AA",
        "Flat 3, 10, High Street, York YO1 1AA",
        "Rose Cottage, Mill Lane, York YO1 1AA",
        "Ivy Cottage, Mill Lane, York YO1 1AA",
    ]
    assert match_address("Apartment 3, 10 High Street, York", opts) == 1
    assert match_address("Rose Cottage, Mill Lane", opts) == 2
    assert match_address("10 High Street", opts) is None  # which flat? don't guess
