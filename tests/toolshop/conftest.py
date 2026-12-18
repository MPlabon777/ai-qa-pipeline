"""Fixtures for the Toolshop ("Practice Software Testing") UI suite.

Env vars:
    TOOLSHOP_URL  target site (default: the planted-bugs build)
                  clean twin: https://practicesoftwaretesting.com

Reuses the root `browser` / `page` fixtures (fresh context per test, failure
screenshots). Tests navigate through the UI from the home page because the
two builds route differently (path routing vs `#/` hash routing).
"""
import os

import pytest
from playwright.sync_api import expect

from toolshop.pages import BotCheckBlocked, HomePage

WITH_BUGS_URL = "https://with-bugs.practicesoftwaretesting.com"
CLEAN_URL = "https://practicesoftwaretesting.com"
# Public demo site backed by a remote API: allow more than the 5s expect default.
EXPECT_TIMEOUT_MS = 10_000

# Documented demo customer (README of testsmith-io/practice-software-testing).
# customer2 rather than customer@: other visitors' failed logins often lock the shared customer@
# account on the public site, which would show up as a false "login broken" bug.
DEMO_CUSTOMER_EMAIL = "customer2@practicesoftwaretesting.com"
DEMO_CUSTOMER_PASSWORD = "welcome01"
DEMO_CUSTOMER_NAME = "Jack Howe"


def pytest_configure(config):
    # Harmless if also registered in pytest.ini; avoids PytestUnknownMarkWarning.
    config.addinivalue_line("markers", "toolshop: Toolshop (practicesoftwaretesting.com) UI suite")


@pytest.fixture(scope="session")
def toolshop_url() -> str:
    return os.environ.get("TOOLSHOP_URL", WITH_BUGS_URL).rstrip("/")


@pytest.fixture(autouse=True)
def _toolshop_expect_timeout():
    expect.set_options(timeout=EXPECT_TIMEOUT_MS)
    yield
    expect.set_options(timeout=5_000)  # Playwright default; keep other suites unaffected


@pytest.fixture
def home(page, toolshop_url) -> HomePage:
    try:
        return HomePage(page, toolshop_url).open()
    except BotCheckBlocked as e:
        # Not an app bug and not a test bug: the site won't serve this network. Skip with the reason.
        pytest.skip(str(e))
