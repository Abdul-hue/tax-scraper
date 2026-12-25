"""
The questionnaire / sign-in loop in RightmoveScraper._reveal_estimate, driven
by a fake page that plays back what Rightmove shows at each step.
"""
import pytest

from scrapers.rightmove import scraper as rm
from scrapers.rightmove.scraper import LoginRequiredError, RightmoveScraper

QUESTIONS = (
    "15, Coatham Vale\nAre you the homeowner?\nYes\nNo\n"
    "Why are you interested in this property?\nPrefer not to say\n"
    "Get monthly email updates?\nYes\nNo\nContinue"
)
LOGIN = "Sign in or create an account to get an instant valuation\nEmail address\nContinue\n" + QUESTIONS
ESTIMATE = "Rightmove estimate\nUpdated: 01 Nov 2026\n£250,000\nApprox range\n£230k - £270k\nProperty sale history"


class FakeHandle:
    """Stands in for the JSHandle page.evaluate_handle() returns."""

    def __init__(self, element):
        self._element = element

    def as_element(self):
        return self._element


class FakeSubmitButton:
    """The questionnaire's submit button: a real .click() (not a JS-dispatched
    one) is what actually advances Rightmove's page, so clicking is what
    performs the screen transition here too."""

    def __init__(self, page):
        self._page = page

    def click(self):
        self._page.submits += 1
        self._page.screen = self._page.on_submit.get(self._page.screen, self._page.screen)

    def inner_text(self):
        return "Continue"


class FakePage:
    """`screens` is what the page shows; `on_submit` maps screen -> next screen."""

    def __init__(self, first, on_submit, after_polls=None):
        self.screen = first
        self.on_submit = on_submit
        self.after_polls = after_polls or {}   # screen -> (polls, next screen): the person acting
        self.polls = 0
        self.submits = 0

    def inner_text(self, _sel):
        self.polls += 1
        if self.screen in self.after_polls:
            n, nxt = self.after_polls[self.screen]
            if self.polls >= n:
                self.screen = nxt
        return self.screen

    def evaluate(self, js, arg=None):
        return "ok"

    def evaluate_handle(self, js, arg=None):
        if js is rm._FIND_QUESTIONNAIRE_SUBMIT_JS:
            return FakeHandle(FakeSubmitButton(self))
        return FakeHandle(None)

    def wait_for_timeout(self, _ms):
        pass


@pytest.fixture
def scraper(monkeypatch, tmp_path):
    monkeypatch.setattr(rm, "SESSION_FILE", tmp_path / "session.json")
    s = RightmoveScraper(take_screenshot=False, login_wait_s=5)
    monkeypatch.setattr(s, "_save_debug", lambda page, label: None)
    return s


def test_questions_then_estimate(scraper):
    page = FakePage(QUESTIONS, {QUESTIONS: ESTIMATE})
    assert "£250,000" in scraper._reveal_estimate(page)
    assert page.submits == 1


def test_login_wall_raises_when_headless(scraper):
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    with pytest.raises(LoginRequiredError, match="signed-in users"):
        scraper._reveal_estimate(page)
    assert page.submits == 1


def test_login_wall_expired_session_message(scraper):
    rm.SESSION_FILE.write_text("{}")
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    with pytest.raises(LoginRequiredError, match="expired"):
        scraper._reveal_estimate(page)


def test_waits_for_sign_in_then_answers_again(scraper):
    # After submit: sign-in panel. The person signs in (a few polls later) and
    # the panel closes back onto the questions, which must be submitted again.
    page = FakePage(
        QUESTIONS,
        {QUESTIONS: LOGIN},
        after_polls={LOGIN: (5, QUESTIONS)},
    )
    # Second submit (after sign-in) reveals the estimate
    page.on_submit = {QUESTIONS: LOGIN}
    original_handle = page.evaluate_handle

    class SecondSubmitButton:
        def click(self):
            page.submits += 1
            page.screen = ESTIMATE

        def inner_text(self):
            return "Continue"

    def evaluate_handle(js, arg=None):
        if js is rm._FIND_QUESTIONNAIRE_SUBMIT_JS and page.submits == 1:
            return FakeHandle(SecondSubmitButton())
        return original_handle(js, arg)

    page.evaluate_handle = evaluate_handle
    assert "£250,000" in scraper._reveal_estimate(page, wait_for_login=True)
    assert page.submits == 2


def test_signed_in_session_goes_straight_to_estimate(scraper):
    page = FakePage(ESTIMATE, {})
    assert "£250,000" in scraper._reveal_estimate(page)
    assert page.submits == 0


@pytest.fixture
def fast_clock(monkeypatch):
    """Each time.monotonic() call moves a second on, so waits finish instantly."""
    t = [0.0]

    def monotonic():
        t[0] += 1.0
        return t[0]

    monkeypatch.setattr(rm.time, "monotonic", monotonic)


def test_auto_login_then_estimate(scraper, monkeypatch):
    scraper.email, scraper.password = "ops@example.com", "secret"
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    calls = []

    def auto_login(p):
        calls.append(1)
        p.screen = QUESTIONS            # panel closes back onto the questions
        p.on_submit = {QUESTIONS: ESTIMATE}
        return "submitted"

    monkeypatch.setattr(scraper, "_auto_login", auto_login)
    assert "£250,000" in scraper._reveal_estimate(page)
    assert calls == [1]
    assert page.submits == 2           # questions answered again after sign-in


def test_auto_login_wrong_password_raises(scraper, monkeypatch, fast_clock):
    scraper.email, scraper.password = "ops@example.com", "wrong"
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    calls = []
    monkeypatch.setattr(scraper, "_auto_login", lambda p: calls.append(1) or "submitted")
    with pytest.raises(LoginRequiredError, match="Automatic Rightmove sign-in did not work"):
        scraper._reveal_estimate(page)
    assert calls == [1]                # tried once, not in a loop


def test_no_credentials_does_not_try_auto_login(scraper, monkeypatch):
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    monkeypatch.setattr(scraper, "_auto_login", lambda p: pytest.fail("should not sign in"))
    with pytest.raises(LoginRequiredError, match="signed-in users"):
        scraper._reveal_estimate(page)


def test_captcha_during_auto_login_hands_over_to_a_person(scraper, monkeypatch):
    scraper.email, scraper.password = "ops@example.com", "secret"
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN})
    monkeypatch.setattr(scraper, "_auto_login", lambda p: "captcha")
    with pytest.raises(LoginRequiredError, match="not a robot"):
        scraper._reveal_estimate(page)


def test_visible_window_never_types_for_the_person(scraper, monkeypatch):
    # In the sign-in window the person signs in; auto sign-in would set off the robot check
    scraper.email, scraper.password = "ops@example.com", "secret"
    page = FakePage(QUESTIONS, {QUESTIONS: LOGIN}, after_polls={LOGIN: (4, ESTIMATE)})
    monkeypatch.setattr(scraper, "_auto_login", lambda p: pytest.fail("must not type in the visible window"))
    assert "£250,000" in scraper._reveal_estimate(page, wait_for_login=True)
