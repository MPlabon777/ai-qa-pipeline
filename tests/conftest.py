"""Shared fixtures: one browser per session, one fresh context/page per test.

No pytest-playwright plugin: fixtures use the Playwright sync API directly.
Env vars:
    BASE_URL  target site (default https://www.saucedemo.com)
    SCREENSHOT_DIR  where failure screenshots go (default output/screenshots)
    HEADED=1  show the browser window
    SLOWMO=300  pause N milliseconds between browser actions, so a person can follow along
"""
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from pages import InventoryPage, LoginPage

ROOT = Path(__file__).resolve().parent.parent
SCREENSHOT_DIR = Path(os.environ.get("SCREENSHOT_DIR", ROOT / "output" / "screenshots"))
DEFAULT_TIMEOUT_MS = 10_000
PASSWORD = "secret_sauce"


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.environ.get("BASE_URL", "https://www.saucedemo.com").rstrip("/")


@pytest.fixture(scope="session")
def browser():
    headed = os.environ.get("HEADED", "0") == "1"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not headed, slow_mo=int(os.environ.get("SLOWMO", "0") or 0))
        yield browser
        browser.close()


@pytest.fixture
def page(browser, request):
    # Fresh context per test = isolated cookies/localStorage (cart state never leaks).
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    page.set_default_timeout(DEFAULT_TIMEOUT_MS)
    request.node._pw_page = page
    yield page
    context.close()


@pytest.fixture
def login_page(page, base_url) -> LoginPage:
    return LoginPage(page, base_url).open()


@pytest.fixture
def logged_in(login_page, page) -> InventoryPage:
    """standard_user already on the inventory page."""
    login_page.login("standard_user", PASSWORD)
    inventory = InventoryPage(page)
    inventory.expect_loaded()
    return inventory


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed:
        return
    page = getattr(item, "_pw_page", None)
    if page is None or page.is_closed():
        return
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^\w.-]+", "_", item.name)
    path = SCREENSHOT_DIR / f"{safe_name}.png"
    try:
        page.screenshot(path=str(path), full_page=True)
        shot = str(path)
    except Exception as exc:  # never mask the real failure
        shot = f"<screenshot failed: {exc}>"
    details = f"current_url: {page.url}\nscreenshot: {shot}\n"
    # Printed to stdout (for console) and appended as a report section so it is
    # written into the JUnit XML <system-out> for the failing testcase.
    print(details)
    report.sections.append(("Captured stdout failure-artifacts", details))
