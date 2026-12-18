"""Contact form validation. No valid form is ever submitted."""
import pytest
from playwright.sync_api import expect

from toolshop.pages import ContactPage

pytestmark = pytest.mark.toolshop


@pytest.fixture
def contact(home, page) -> ContactPage:
    home.nav_contact.click()
    form = ContactPage(page)
    form.expect_loaded()
    return form


def test_contact_form_validates_required_fields_and_email_format(contact):
    contact.submit.click()
    expect(contact.error("first-name")).to_have_text("First name is required")
    expect(contact.error("last-name")).to_have_text("Last name is required")
    expect(contact.error("email")).to_have_text("Email is required")
    expect(contact.error("subject")).to_have_text("Subject is required")
    expect(contact.error("message")).to_have_text("Message is required")

    contact.email.fill("not-an-email")
    contact.message.fill("too short")
    contact.submit.click()
    expect(contact.error("email")).to_have_text("Email format is invalid")
    expect(contact.error("message")).to_have_text("Message must be minimal 50 characters")


def test_contact_subject_options(contact):
    options = [o.strip() for o in contact.subject_options.all_inner_texts()][1:]  # drop placeholder
    assert options == [
        "Customer service",
        "Webmaster",
        "Return",
        "Payments",
        "Warranty",
        "Status of my order",
    ]
