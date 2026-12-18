"""Customer sign-in with the documented demo account, plus negative cases.

The negative case deliberately uses an unknown email so repeated runs never
lock out the shared demo customer on the public site.
"""
import re

import pytest
from playwright.sync_api import expect

from toolshop.conftest import DEMO_CUSTOMER_EMAIL, DEMO_CUSTOMER_NAME, DEMO_CUSTOMER_PASSWORD
from toolshop.pages import LoginPage

pytestmark = pytest.mark.toolshop


@pytest.fixture
def login_form(home, page) -> LoginPage:
    home.nav_sign_in.click()
    form = LoginPage(page)
    form.expect_loaded()
    return form


def test_demo_customer_can_sign_in(login_form, page):
    login_form.login(DEMO_CUSTOMER_EMAIL, DEMO_CUSTOMER_PASSWORD)
    expect(page).to_have_url(re.compile(r"/account$"))
    expect(login_form.page_title).to_have_text("My account")
    expect(login_form.nav_menu).to_contain_text(DEMO_CUSTOMER_NAME)


def test_unknown_credentials_are_rejected(login_form, page):
    login_form.login("no-such-user@example.com", "NotTheRightPassw0rd!")
    expect(login_form.login_error).to_have_text("Invalid email or password")
    expect(page).to_have_url(re.compile(r"/auth/login$"))


def test_empty_login_shows_field_validation(login_form):
    login_form.submit.click()
    expect(login_form.email_error).to_have_text("Email is required")
    expect(login_form.password_error).to_have_text("Password is required")
