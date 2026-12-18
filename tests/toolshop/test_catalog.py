"""Product catalogue: listing, navigation labels, search, filters, sorting, detail."""
import re

import pytest
from playwright.sync_api import expect

from toolshop.pages import ProductPage, parse_money

pytestmark = pytest.mark.toolshop

PRICE_RE = re.compile(r"^\$\d+\.\d{2}$")


def test_home_lists_priced_products_with_pagination(home):
    expect(home.product_cards).to_have_count(9)
    names, prices = home.names(), home.prices()
    assert len(names) == len(prices) == 9
    assert all(names), f"every product card needs a name: {names}"
    bad_prices = [p for p in prices if not PRICE_RE.match(p)]
    assert not bad_prices, f"malformed prices on cards: {bad_prices}"
    # The catalogue has more than 9 products, so the user must be able to page.
    expect(home.next_page_button).to_be_visible()


def _home_link_opens_catalogue(home) -> bool:
    home.nav_contact.click()
    expect(home.product_names).to_have_count(0)  # left the catalogue
    home.nav_home.click()
    try:
        expect(home.product_names.first).to_be_visible()
        return True
    except AssertionError:
        return False


def test_navigation_and_toolbar_labels(home, page):
    home.categories_menu.click()
    expect(home.category_menu_items.first).to_be_visible()
    actual = {
        "category menu": [t.strip() for t in home.category_menu_items.all_inner_texts()],
        "contact link": home.nav_contact.inner_text().strip(),
        "search button": home.search_button.inner_text().strip(),
        "sort heading": page.locator("h4").first.inner_text().strip(),
        "home link opens catalogue": _home_link_opens_catalogue(home),
    }
    expected = {
        "category menu": ["Hand Tools", "Power Tools", "Other", "Special Tools", "Rentals"],
        "contact link": "Contact",
        "search button": "Search",
        "sort heading": "Sort",
        "home link opens catalogue": True,
    }
    assert actual == expected


def test_search_returns_only_matching_products(home):
    before = home.names()
    home.search("pliers")
    names = home.wait_for_listing_change(before)
    assert names, "search for 'pliers' returned nothing"
    non_matching = [n for n in names if "pliers" not in n.lower()]
    assert not non_matching, f"search results not matching 'pliers': {non_matching}"


def test_search_without_matches_shows_empty_state(home):
    home.search("zzqqxx-no-such-tool")
    expect(home.product_names).to_have_count(0)
    expect(home.no_results).to_have_text("There are no products found.")


def test_category_filter_shows_only_that_category(home):
    names = home.filter_by_category("Hammer")
    assert names, "Hammer category returned no products"
    off_category = [n for n in names if "hammer" not in n.lower()]
    assert not off_category, f"non-hammer products under the Hammer filter: {off_category}"


@pytest.mark.parametrize(
    "label, key, reverse",
    [
        ("Name (A - Z)", "name", False),
        ("Name (Z - A)", "name", True),
        ("Price (Low - High)", "price", False),
        ("Price (High - Low)", "price", True),
    ],
)
def test_sort_orders_products(home, label, key, reverse):
    home.sort_by(label)
    if key == "name":
        actual = home.names()
        expected = sorted(actual, key=str.casefold, reverse=reverse)
    else:
        actual = [parse_money(p) for p in home.prices()]
        expected = sorted(actual, reverse=reverse)
    assert len(actual) == 9
    assert actual == expected, f"'{label}' rendered {actual}"


def test_product_detail_matches_listing(home, page):
    listing_price = parse_money(home.card_price("Pliers"))
    home.open_product("Pliers")
    product = ProductPage(page)
    product.expect_loaded("Pliers")
    expect(page).to_have_url(re.compile(r"/product/"))
    expect(product.unit_price).to_have_text(str(listing_price))
    expect(product.description).not_to_be_empty()
    expect(product.quantity).to_have_value("1")
    expect(product.add_to_cart_button).to_be_enabled()
