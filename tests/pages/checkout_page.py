import re

from playwright.sync_api import Page, expect


class CheckoutPage:
    """Checkout step one (information), step two (overview) and complete page."""

    def __init__(self, page: Page):
        self.page = page
        self.first_name = page.locator('[data-test="firstName"]')
        self.last_name = page.locator('[data-test="lastName"]')
        self.postal_code = page.locator('[data-test="postalCode"]')
        self.continue_button = page.locator('[data-test="continue"]')
        self.finish_button = page.locator('[data-test="finish"]')
        self.error = page.locator('[data-test="error"]')
        self.complete_header = page.locator('[data-test="complete-header"]')

    def expect_information_step(self) -> None:
        expect(self.page).to_have_url(re.compile(r".*/checkout-step-one\.html"))

    def fill_information(self, first: str, last: str, postal: str) -> None:
        self.first_name.fill(first)
        self.last_name.fill(last)
        self.postal_code.fill(postal)

    def continue_to_overview(self) -> None:
        self.continue_button.click()

    def finish(self) -> None:
        expect(self.page).to_have_url(re.compile(r".*/checkout-step-two\.html"))
        self.finish_button.click()
