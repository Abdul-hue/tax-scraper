"""A fake Playwright for the Phase 4 browser-cleanup tests (Stage 11f).

Patch a scraper module's ``sync_playwright`` with ``FakePlaywright(...)``.
Any of these steps can be made to raise with ``fail_at``:
``start``, ``launch``, ``launch_persistent_context``, ``new_context``,
``new_page``, ``goto``, ``screenshot``; ``fail_times`` limits how often that
step fails (default: every time), so a retry can succeed. Close calls can be
made to raise with ``fail_close`` (a set of "browser", "context", "page",
"playwright").

``events`` records every open and close in order; ``open_objects()`` lists
what is still open. ``page_url`` keeps every page on one URL; ``html`` is what
``page.content()`` returns; ``page.locator()`` matches nothing (count 0, empty
text). Nothing here touches a real browser or the network.
"""
from __future__ import annotations

from unittest import mock


class Injected(RuntimeError):
    """The error a fake step raises."""


class FakePlaywright:
    def __init__(self, fail_at: str | None = None, fail_close=(),
                 page_url: str | None = None, html: str = "<html><body></body></html>",
                 fail_times: int | None = None):
        self.fail_at = fail_at
        self.fail_times = fail_times  # None: fail every time
        self.fail_close = set(fail_close)
        self.page_url = page_url      # if set, every page stays on this URL
        self.html = html              # what page.content() returns
        self.events: list[str] = []
        self._open: dict[int, str] = {}
        self.chromium = _FakeBrowserType(self)
        self.firefox = self.chromium
        self.webkit = self.chromium

    # ``sync_playwright()`` returns the object; both ``.start()`` and
    # ``with sync_playwright() as p`` are supported.
    def __call__(self):
        return self

    def start(self):
        self._maybe_fail("start")
        self._opened(self, "playwright")
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False

    def stop(self):
        self._closed(self, "playwright")

    # ── bookkeeping ──────────────────────────────────────────────────────────
    def _maybe_fail(self, step: str):
        if self.fail_at == step:
            if self.fail_times is not None:
                if self.fail_times <= 0:
                    return
                self.fail_times -= 1
            raise Injected(f"{step} failed")

    def _opened(self, obj, kind: str):
        self._open[id(obj)] = kind
        self.events.append(f"open:{kind}")

    def _closed(self, obj, kind: str):
        self.events.append(f"close:{kind}")
        self._open.pop(id(obj), None)
        if kind in self.fail_close:
            raise Injected(f"{kind} close failed")

    def open_objects(self) -> list[str]:
        return sorted(self._open.values())

    def closes(self) -> list[str]:
        return [e.split(":", 1)[1] for e in self.events if e.startswith("close:")]


class _FakeBrowserType:
    def __init__(self, pw: FakePlaywright):
        self.pw = pw
        self.executable_path = "/fake/chromium"

    def launch(self, **kw):
        self.pw._maybe_fail("launch")
        return _FakeBrowser(self.pw)

    def launch_persistent_context(self, user_data_dir=None, **kw):
        self.pw._maybe_fail("launch_persistent_context")
        return _FakeContext(self.pw, browser=None)


class _FakeBrowser:
    def __init__(self, pw: FakePlaywright):
        self.pw = pw
        self.contexts: list[_FakeContext] = []
        pw._opened(self, "browser")

    def new_context(self, **kw):
        self.pw._maybe_fail("new_context")
        ctx = _FakeContext(self.pw, browser=self)
        self.contexts.append(ctx)
        return ctx

    def new_page(self, **kw):
        # Browser.new_page makes its own context, as Playwright does.
        return self.new_context().new_page()

    def is_connected(self):
        return id(self) in self.pw._open

    def close(self):
        # A real browser closes its contexts and pages with it.
        for ctx in self.contexts:
            for page in ctx.pages:
                self.pw._open.pop(id(page), None)
            self.pw._open.pop(id(ctx), None)
        self.pw._closed(self, "browser")


class _FakeContext:
    def __init__(self, pw: FakePlaywright, browser):
        self.pw = pw
        self.browser = browser
        self.pages: list = []
        pw._opened(self, "context")

    def new_page(self):
        self.pw._maybe_fail("new_page")
        page = _FakePage(self.pw, self)
        self.pages.append(page)
        return page

    def __getattr__(self, name):          # set_default_timeout, add_init_script, ...
        return mock.MagicMock(name=f"context.{name}")

    def close(self):
        for page in self.pages:
            self.pw._open.pop(id(page), None)
        self.pw._closed(self, "context")


class _FakePage:
    def __init__(self, pw: FakePlaywright, context):
        self.pw = pw
        self.context = context
        self.url = pw.page_url or "about:blank"
        pw._opened(self, "page")

    def goto(self, url, **kw):
        self.pw._maybe_fail("goto")
        self.url = self.pw.page_url or url

    def screenshot(self, **kw):
        self.pw._maybe_fail("screenshot")
        return b"\x89PNG fake"

    def content(self):
        return self.pw.html

    def locator(self, selector, **kw):
        return _EmptyLocator()

    def __getattr__(self, name):          # locator, wait_for_timeout, content, ...
        return mock.MagicMock(name=f"page.{name}")

    def close(self):
        self.pw._closed(self, "page")


CM_RESULT_SELECTOR = "div.govuk-grid-column-two-thirds p.govuk-body"
CM_RESULT_TEXT = "Your child maintenance calculation is 50.00 per week."


class _TextLocator:
    """A locator matching the given texts (``nth(i).inner_text()``)."""

    def __init__(self, texts):
        self.texts = list(texts)

    def count(self):
        return len(self.texts)

    def nth(self, i):
        loc = _TextLocator([self.texts[i]])
        return loc

    def inner_text(self, **kw):
        return self.texts[0] if self.texts else ""


def child_maintenance_result(text: str = CM_RESULT_TEXT):
    """Opt-in patch: the fake page shows one child maintenance result
    paragraph (batch 3, §C.15.9: a page without one is now an error)."""
    real = _FakePage.locator

    def locator(self, selector, **kw):
        if selector == CM_RESULT_SELECTOR:
            return _TextLocator([text])
        return real(self, selector, **kw)
    return mock.patch.object(_FakePage, "locator", locator)


class _EmptyLocator:
    """A locator that matches nothing: count() is 0, text is empty."""
    first = property(lambda self: self)
    last = property(lambda self: self)

    def nth(self, i):
        return self

    def locator(self, *a, **kw):
        return self

    def count(self):
        return 0

    def all(self):
        return []

    def is_visible(self, **kw):
        return False

    def inner_text(self, **kw):
        return ""

    def text_content(self, **kw):
        return ""

    def __getattr__(self, name):          # click, fill, ... do nothing
        return mock.MagicMock(name=f"locator.{name}")
