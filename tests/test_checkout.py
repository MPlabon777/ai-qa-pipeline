import pytest
from playwright.sync_api import expect

from conftest import PASSWORD
from pages import CartPage, CheckoutPage, InventoryPage

BACKPACK = "Sauce Labs Backpack"


def _go_to_checkout_information(inventory: InventoryPage, page) -> CheckoutPage:
    inventory.add_to_cart(BACKPACK)
    expect(inventory.cart_badge).to_have_text("1")
    inventory.open_cart()
    cart = CartPage(page)
    cart.expect_loaded()
    expect(cart.item_names).to_have_text([BACKPACK])
    cart.checkout()
    checkout = CheckoutPage(page)
    checkout.expect_information_step()
    return checkout


@pytest.mark.smoke
def test_full_checkout_completes(logged_in, page):
    checkout = _go_to_checkout_information(logged_in, page)
    checkout.fill_information("Ada", "Lovelace", "10001")
    checkout.continue_to_overview()
    checkout.finish()
    expect(checkout.complete_header).to_have_text("Thank you for your order!")


@pytest.mark.regression
def test_checkout_requires_first_name(logged_in, page):
    checkout = _go_to_checkout_information(logged_in, page)
    checkout.fill_information("", "Lovelace", "10001")
    checkout.continue_to_overview()
    expect(checkout.error).to_contain_text("First Name is required")
    checkout.expect_information_step()


# ---------------------------------------------------------------------------
# Intentional failure for the AI triage demo (do NOT fix).
# ---------------------------------------------------------------------------

@pytest.mark.demo_failure
def test_problem_user_last_name_is_kept(login_page, page):
    """DEMO FAILURE - category: REAL PRODUCT BUG.

    For problem_user, typing into the Last Name field on checkout information
    does not stick (an intentional bug on the site). The test asserts the field
    holds what was typed, so it fails with a Playwright assertion
    (to_have_value) showing the field value is not 'Lovelace'.
    """
    login_page.login("problem_user", PASSWORD)
    inventory = InventoryPage(page)
    inventory.expect_loaded()
    checkout = _go_to_checkout_information(inventory, page)
    checkout.first_name.fill("Ada")
    checkout.last_name.press_sequentially("Lovelace")
    expect(checkout.last_name).to_have_value("Lovelace", timeout=3_000)
