"""Skip advert and tracker requests in a scraper's browser.

The sites load up to several hundred advert requests per page. They delay the
page, use CPU on the shared server and are not part of the evidence. Only the
hosts below are refused; the site's own files are never touched, nor are its
cookie banner or any bot check.

``SCRAPER_BLOCK_ADS`` (default on): an explicit ``0``, ``false``, ``no`` or
``off`` turns it off. Read on every call, like ``SCRAPER_DEBUG_ARTIFACTS``.
"""
from __future__ import annotations

import os

ENV_NAME = "SCRAPER_BLOCK_ADS"
_OFF = {"0", "false", "no", "off"}

_AD_HOSTS = (
    "doubleclick.net", "googlesyndication.com", "googletagservices.com", "googleadservices.com",
    "googletagmanager.com", "google-analytics.com", "adservice.google.com",
    "fundingchoicesmessages.google.com",      # Google's advert-consent box
    "criteo.com", "criteo.net", "pubmatic.com", "rubiconproject.com", "adnxs.com",
    "amazon-adsystem.com", "taboola.com", "outbrain.com", "openx.net", "casalemedia.com",
    "media.net", "3lift.com", "sharethrough.com", "smartadserver.com", "teads.tv", "id5-sync.com",
    "moatads.com", "doubleverify.com", "adsafeprotected.com", "quantserve.com",
    "scorecardresearch.com", "demdex.net", "omtrdc.net", "hotjar.com", "clarity.ms",
    "connect.facebook.net", "bat.bing.com", "analytics.tiktok.com", "ct.pinterest.com",
)


def ad_blocking_enabled() -> bool:
    return os.getenv(ENV_NAME, "true").strip().lower() not in _OFF


def ad_block_args(also: tuple[str, ...] = ()) -> list[str]:
    """Chromium launch arguments: the hosts above (and their subdomains) do not
    resolve, nor do ``also``, hosts one site can do without. Done inside the
    browser on purpose: a Playwright ``route`` handler would run Python for
    every advert request and switch off the page cache."""
    if not ad_blocking_enabled():
        return []
    rules = ",".join(f"MAP {host} ~NOTFOUND,MAP *.{host} ~NOTFOUND" for host in _AD_HOSTS + also)
    return [f"--host-resolver-rules={rules}"]
