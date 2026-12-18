from playwright.sync_api import Page, expect


class LoginPage:
    """Customer sign-in page (reached via the 'Sign in' nav link)."""

    def __init__(self, page: Page):
        self.page = page
        self.email = page.locator('[data-test="email"]')
        self.password = page.locator('[data-test="password"]')
        self.submit = page.locator('[data-test="login-submit"]')
        self.login_error = page.locator('[data-test="login-error"]')
        self.email_error = page.locator('[data-test="email-error"]')
        self.password_error = page.locator('[data-test="password-error"]')
        # Post-login account page
        self.page_title = page.locator('[data-test="page-title"]')
        self.nav_menu = page.locator('[data-test="nav-menu"]')

    def expect_loaded(self) -> None:
        expect(self.submit).to_be_visible()

    def login(self, email: str, password: str) -> None:
        self.email.fill(email)
        self.password.fill(password)
        self.submit.click()
