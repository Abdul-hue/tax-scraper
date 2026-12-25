"""
Evidence image for a PropertyData valuation.

PropertyData is an API, so there is no web page to screenshot. Instead the result is
drawn as a small, clearly labelled page (rendered locally by Playwright, no network)
and that is screenshotted and uploaded to S3 like the other scrapers' screenshots.
The page says it was generated from the API answer and when that answer was retrieved.
"""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .models import PropertyValuation
from ..common.naming import evidence_name
from ..common.cleanup import close_quietly_on_error

logger = logging.getLogger(__name__)

# Fallback when S3 is unavailable; main.py serves backend/static at /static
LOCAL_DIR = Path(__file__).resolve().parents[2] / "static" / "screenshots"


def _uk_zone():
    """Europe/London, or UTC where the OS has no time-zone data (Windows without tzdata)."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/London")
    except Exception:
        return timezone.utc


def _uk_time(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(_uk_zone()).strftime("%d %b %Y, %H:%M %Z")
    except (TypeError, ValueError):
        return iso or ""


def build_evidence_html(r: PropertyValuation) -> str:
    e = lambda v: html.escape(str(v if v is not None else ""))
    change = r.change_since_last_sold
    if change and r.change_since_last_sold_pct:
        change += f" ({r.change_since_last_sold_pct})"
    rows = [
        ("Address searched", r.query_address),
        ("Matched address", r.matched_address),
        ("UPRN", r.uprn),
        ("Estimated value", r.estimate or "No estimate"),
        ("Why no estimate", r.error if not r.estimate else ""),
        ("Confidence", (r.confidence or "").capitalize()),
        ("Last sold", f"{_money_or(r.last_sold_price)} on {r.last_sold}" if r.last_sold else "No sales on record"),
        ("Change since last sold", change),
    ]
    value_attr = ' class="value"'
    detail_rows = "".join(
        f"<tr><th>{e(k)}</th><td{value_attr if k == 'Estimated value' and r.estimate else ''}>{e(v)}</td></tr>"
        for k, v in rows if v
    )
    sales_rows = "".join(f"<tr><td>{e(s.get('date'))}</td><td>{e(s.get('price'))}</td></tr>"
                         for s in r.sale_history) or '<tr><td colspan="2">No sales on record</td></tr>'

    nearby = ""
    n = r.nearby_sales
    if n:
        n_rows = "".join(
            f"<tr><td>{e(s.get('date'))}</td><td>{e(s.get('address'))}</td><td>{e(s.get('price'))}</td></tr>"
            for s in n.sales)
        nearby = f"""
<h2>Nearby sales: {e(n.label.lower())} near {e(n.postcode)}</h2>
<div class="sub">Local evidence, not a valuation of this property. The {e(n.sales_analysed)} nearest
recorded sales from {e(n.date_earliest)} to {e(n.date_latest)} (PropertyData /sold-prices).</div>
<table class="details">
<tr><th>Average sold price</th><td class="value">{e(n.average)}</td></tr>
<tr><th>Typical range (middle 80%)</th><td>{e(n.range)}</td></tr>
</table>
<table class="sales"><tr><th>Date sold</th><th>Address</th><th>Price</th></tr>{n_rows}</table>"""
    return f"""<!DOCTYPE html>
<html lang="en-GB"><head><meta charset="utf-8"><title>Property valuation</title>
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; color: #1f2328; background: #fff; margin: 0; padding: 28px 32px; width: 760px; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .sub {{ color: #57606a; font-size: 12px; margin-bottom: 18px; }}
  table {{ border-collapse: collapse; width: 100%; margin-bottom: 18px; font-size: 14px; }}
  th, td {{ text-align: left; padding: 7px 10px; border-bottom: 1px solid #d0d7de; vertical-align: top; }}
  .details th {{ width: 210px; color: #57606a; font-weight: 600; }}
  .sales th {{ background: #f6f8fa; }}
  .value {{ font-size: 18px; font-weight: 700; color: #1a7f37; }}
  h2 {{ font-size: 15px; margin: 6px 0 8px; }}
  .foot {{ color: #57606a; font-size: 11px; border-top: 1px solid #d0d7de; padding-top: 10px; }}
</style></head><body>
<h1>Property valuation</h1>
<div class="sub">Source: PropertyData API (api.propertydata.co.uk, /property endpoint).
Data retrieved {e(_uk_time(r.scraped_at))}.</div>
<table class="details">{detail_rows}</table>
<h2>Sale history (HM Land Registry)</h2>
<table class="sales"><tr><th>Date sold</th><th>Price</th></tr>{sales_rows}</table>{nearby}
<div class="foot">Generated from the PropertyData API response; this is not a screenshot of a website.
The estimate is PropertyData's automated valuation, not a surveyor's or lender's valuation.</div>
</body></html>"""


def _money_or(v) -> str:
    return f"£{v:,}" if isinstance(v, (int, float)) else ""


def _launch(p, headless: bool):
    """Playwright's own Chromium (Docker), else installed Chrome or Edge (laptop without `playwright install`)."""
    errors = []
    for channel in (None, "chrome", "msedge"):
        try:
            return p.chromium.launch(headless=headless, **({"channel": channel} if channel else {}))
        except Exception as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise RuntimeError("no browser to render evidence: " + "; ".join(errors))


def render_evidence(r: PropertyValuation, headless: bool = True) -> Optional[str]:
    """
    Screenshot the evidence page and upload it to S3, falling back to a local file
    under /static/screenshots/. Returns the image URL, or None (non-fatal).
    """
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = _launch(p, headless)
            try:
                page = browser.new_page(viewport={"width": 824, "height": 600})
                page.set_content(build_evidence_html(r), wait_until="load")
                png = page.screenshot(full_page=True)
            finally:
                # A close error no longer replaces an earlier error (Stage 11f).
                close_quietly_on_error(browser, "browser", logger)
    except Exception as e:
        logger.warning("PropertyData evidence screenshot failed (non-fatal): %s", e)
        return None

    slug = re.sub(r"[^A-Z0-9]", "", (r.postcode or r.uprn or "property").upper()) or "property"
    name = evidence_name(f"propertydata_{slug}", ".png")
    try:
        from app.core.s3 import upload_screenshot_to_s3_sync
        return upload_screenshot_to_s3_sync(png, name)
    except Exception as e:
        # e.g. no AWS config, or antivirus HTTPS scanning on the laptop breaking the S3 upload:
        # keep the image locally instead, served by FastAPI at /static/screenshots/
        logger.warning("PropertyData evidence: S3 upload failed (%s); saving locally", e)
    try:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        (LOCAL_DIR / name).write_bytes(png)
        return f"/static/screenshots/{name}"
    except OSError as e:
        logger.warning("PropertyData evidence: could not save locally either: %s", e)
        return None
