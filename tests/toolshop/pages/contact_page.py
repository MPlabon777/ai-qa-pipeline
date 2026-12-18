from playwright.sync_api import Page, expect


class ContactPage:
    """Contact form. Tests here never submit a valid form (no real messages sent)."""

    def __init__(self, page: Page):
        self.page = page
        self.first_name = page.locator('[data-test="first-name"]')
        self.last_name = page.locator('[data-test="last-name"]')
        self.email = page.locator('[data-test="email"]')
        self.subject = page.locator('[data-test="subject"]')
        self.subject_options = page.locator('[data-test="subject"] option')
        self.message = page.locator('[data-test="message"]')
        self.submit = page.locator('[data-test="contact-submit"]')

    def expect_loaded(self) -> None:
        expect(self.submit).to_be_visible()

    def error(self, field: str):
        return self.page.locator(f'[data-test="{field}-error"]')
