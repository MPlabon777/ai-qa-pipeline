import pytest
from playwright.sync_api import expect

from conftest import PASSWORD
from pages import InventoryPage

BACKPACK = "Sauce Labs Backpack"
BIKE_LIGHT = "Sauce Labs Bike Light"


@pytest.mark.smoke
def test_inventory_shows_six_items(logged_in):
    expect(logged_in.items).to_have_count(6)


@pytest.mark.regression
def test_sort_by_price_low_to_high(logged_in):
    logged_in.sort_by(InventoryPage.SORT_PRICE_LOW_HIGH)
    expect(logged_in.sort_select).to_have_value(InventoryPage.SORT_PRICE_LOW_HIGH)
    prices = logged_in.prices()
    assert len(prices) == 6
    assert prices == sorted(prices)


@pytest.mark.regression
def test_sort_by_name_z_to_a(logged_in):
    logged_in.sort_by(InventoryPage.SORT_NAME_ZA)
    expect(logged_in.sort_select).to_have_value(InventoryPage.SORT_NAME_ZA)
    names = logged_in.names()
    assert len(names) == 6
    assert names == sorted(names, reverse=True)


@pytest.mark.smoke
def test_add_and_remove_items_updates_cart_badge(logged_in):
    expect(logged_in.cart_badge).to_have_count(0)
    logged_in.add_to_cart(BACKPACK)
    expect(logged_in.cart_badge).to_have_text("1")
    logged_in.add_to_cart(BIKE_LIGHT)
    expect(logged_in.cart_badge).to_have_text("2")
    logged_in.remove_from_cart(BACKPACK)
    expect(logged_in.cart_badge).to_have_text("1")
    logged_in.remove_from_cart(BIKE_LIGHT)
    expect(logged_in.cart_badge).to_have_count(0)


# ---------------------------------------------------------------------------
# Intentional failure for the AI triage demo (do NOT fix).
# ---------------------------------------------------------------------------

@pytest.mark.demo_failure
def test_problem_user_sort_z_to_a(login_page, page):
    """DEMO FAILURE - category: REAL PRODUCT BUG.

    For problem_user, choosing "Name (Z to A)" does not reorder the products
    (an intentional bug on the site). The test asserts the list is reversed
    alphabetically, so it fails with an AssertionError showing the unsorted list.
    """
    login_page.login("problem_user", PASSWORD)
    inventory = InventoryPage(page)
    inventory.expect_loaded()
    page.once("dialog", lambda d: d.dismiss())  # site may raise an alert on sort
    inventory.sort_by(InventoryPage.SORT_NAME_ZA)
    names = inventory.names()
    assert names == sorted(names, reverse=True), (
        f"Products not sorted Z->A after selecting 'Name (Z to A)': {names}"
    )
