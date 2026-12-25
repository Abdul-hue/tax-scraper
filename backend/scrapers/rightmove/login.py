"""
Sign in to Rightmove once and save the session for the scraper.

Rightmove only shows the instant valuation to signed-in users. Run this from
the backend folder:

    venv\\Scripts\\python -m scrapers.rightmove.login

A Chrome window opens on Rightmove's sign-in page and fills in RIGHTMOVE_EMAIL
and RIGHTMOVE_PASSWORD from .env. If Rightmove shows a security check, solve it
in the window. Once signed in, the login is saved automatically to
output/rightmove/session.json (or RIGHTMOVE_SESSION_FILE) and the window closes.
On a server without a screen, run this on a laptop and copy that file across.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

from .scraper import SESSION_FILE, RightmoveScraper

WAIT_MINUTES = 10


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    scraper = RightmoveScraper(
        take_screenshot=False,
        email=os.getenv("RIGHTMOVE_EMAIL", ""),
        password=os.getenv("RIGHTMOVE_PASSWORD", ""),
    )
    print("\nOpening Rightmove's sign-in page in a Chrome window...")
    if scraper.email:
        print("  Your email and password from .env are filled in for you.")
    else:
        print("  RIGHTMOVE_EMAIL is not set in .env: type your email and password in the window.")
    print("  If Rightmove shows a security check ('not a robot'), solve it in the window.")
    print(f"  Waiting up to {WAIT_MINUTES} minutes for you to be signed in...\n")

    with sync_playwright() as p:
        browser = scraper._launch(p, proxy=None, headless=False)
        try:
            page = scraper.new_context(browser, headless=False).new_page()
            if scraper.assisted_login(page, WAIT_MINUTES * 60):
                print(f"Signed in. Login saved to {SESSION_FILE}")
                print("Searches from the Rightmove tab will now use it, hidden.")
                return 0
            print("Not signed in within the time limit; nothing saved. Run this again to retry.")
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
