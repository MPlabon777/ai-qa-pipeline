import time

import pytest
from playwright.sync_api import expect

from conftest import PASSWORD
from pages import InventoryPage, LoginPage


@pytest.mark.smoke
def test_valid_login_lands_on_inventory(login_page, page):
    login_page.login("standard_user", PASSWORD)
    InventoryPage(page).expect_loaded()


@pytest.mark.smoke
def test_locked_out_user_sees_lockout_error(login_page):
    login_page.login("locked_out_user", PASSWORD)
    expect(login_page.error).to_contain_text("Sorry, this user has been locked out.")


@pytest.mark.regression
def test_empty_username_shows_error(login_page):
    login_page.login("", PASSWORD)
    expect(login_page.error).to_contain_text("Username is required")


@pytest.mark.regression
def test_empty_password_shows_error(login_page):
    login_page.login("standard_user", "")
    expect(login_page.error).to_contain_text("Password is required")


@pytest.mark.smoke
def test_logout_returns_to_login(logged_in, page, base_url):
    logged_in.logout()
    expect(LoginPage(page, base_url).login_button).to_be_visible()
    expect(page).to_have_url(base_url + "/")


# ---------------------------------------------------------------------------
# Intentional failures for the AI triage demo (do NOT fix).
# ---------------------------------------------------------------------------

@pytest.mark.demo_failure
def test_login_with_outdated_locator(login_page, page):
    """DEMO FAILURE - category: BROKEN TEST / OUTDATED LOCATOR.

    The app is fine; the test is wrong. It clicks '#login-btn', a selector that
    no longer exists (the real button is '#login-button'). Expected failure:
    playwright TimeoutError after 3s waiting for locator('#login-btn').
    """
    login_page.username.fill("standard_user")
    login_page.password.fill(PASSWORD)
    page.locator("#login-btn").click(timeout=3_000)
    InventoryPage(page).expect_loaded()


@pytest.mark.demo_failure
def test_performance_glitch_user_login_within_budget(login_page, page):
    """DEMO FAILURE - category: PERFORMANCE / ENVIRONMENT (may be flaky).

    performance_glitch_user must reach the inventory page within a strict
    1500 ms budget. The site deliberately delays this user's login, so this
    usually fails on an AssertionError about the measured duration; on a very
    fast run it can pass, which is exactly the flaky/perf signal to triage.
    """
    budget_ms = 1500
    start = time.perf_counter()
    login_page.login("performance_glitch_user", PASSWORD)
    InventoryPage(page).expect_loaded(timeout=15_000)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms <= budget_ms, (
        f"Login took {elapsed_ms:.0f} ms, exceeding the {budget_ms} ms performance budget"
    )
