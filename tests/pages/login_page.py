from playwright.sync_api import Page, expect


class LoginPage:
    """Sauce Demo login screen."""

    def __init__(self, page: Page, base_url: str):
        self.page = page
        self.base_url = base_url
        self.username = page.locator('[data-test="username"]')
        self.password = page.locator('[data-test="password"]')
        self.login_button = page.locator('[data-test="login-button"]')
        self.error = page.locator('[data-test="error"]')

    def open(self) -> "LoginPage":
        self.page.goto(self.base_url + "/")
        expect(self.login_button).to_be_visible()
        return self

    def login(self, username: str, password: str) -> None:
        self.username.fill(username)
        self.password.fill(password)
        self.login_button.click()
