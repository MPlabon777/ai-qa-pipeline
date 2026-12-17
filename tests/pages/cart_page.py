import re

from playwright.sync_api import Page, expect


class CartPage:
    """Shopping cart page."""

    def __init__(self, page: Page):
        self.page = page
        self.items = page.locator('[data-test="inventory-item"]')
        self.item_names = page.locator('[data-test="inventory-item-name"]')
        self.checkout_button = page.locator('[data-test="checkout"]')

    def expect_loaded(self) -> None:
        expect(self.page).to_have_url(re.compile(r".*/cart\.html"))

    def checkout(self) -> None:
        self.checkout_button.click()
