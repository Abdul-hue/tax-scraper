"""TraceSmart's feedback survey, kept off the page (2026-12-29).

TraceSmart uses Pendo to show surveys ("bannerNpsSurvey"). One covered the
Search button (#inputbut) and every search failed: "subtree intercepts pointer
events". The survey is hidden, never answered or closed: nothing is sent to
Pendo and nothing on the IDU account changes.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Runs before any script of every page the context opens, so a survey that
# appears late is hidden too. A constructed stylesheet, not a <style> element,
# because a page's Content-Security-Policy can refuse the element.
_HIDE_JS = """
(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('#pendo-base, #pendo-backdrop, #pendo-guide-container { display: none !important; }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
})();
"""


def hide(context) -> None:
    """Call once on a new browser context, before it opens a page. Never
    raises: without it a search still works whenever no survey is shown."""
    try:
        context.add_init_script(_HIDE_JS)
    except Exception as exc:
        logger.warning("IDU: could not set up survey hiding: %s", exc)
