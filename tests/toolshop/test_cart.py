"""Cart: quantity selection, add-to-cart feedback and price arithmetic.

Uses in-stock seed products ('Pliers', 'Bolt Cutters'). Carts are anonymous
and per browser context, so no account or order is created.
"""
import pytest
from playwright.sync_api import expect

from toolshop.pages import CartPage, ProductPage, parse_money

pytestmark = pytest.mark.toolshop


def _add_product(home, page, name: str, expected_badge: str) -> ProductPage:
    home.open_product(name)
    product = ProductPage(page)
    product.expect_loaded(name)
    product.add_to_cart()
    expect(product.cart_quantity).to_have_text(expected_badge)
    return product


def test_quantity_selector_and_add_to_cart(home, page):
    home.open_product("Pliers")
    product = ProductPage(page)
    product.expect_loaded("Pliers")
    unit = parse_money(product.unit_price.inner_text())

    product.increase_quantity.click()
    expect(product.quantity).to_have_value("2")

    product.add_to_cart()
    expect(product.added_toast).to_be_visible()
    expect(product.cart_quantity).to_have_text("2")

    home.open_cart()
    cart = CartPage(page)
    cart.expect_loaded(1)
    (line,) = cart.lines()
    assert (line.title, line.quantity) == ("Pliers", 2)
    assert line.line_price == unit * 2, f"line price {line.line_price} != 2 x {unit}"


def test_cart_line_prices_and_total_add_up(home, page):
    _add_product(home, page, "Pliers", "1")
    home.open()  # direct navigation: the cart lives in browser storage
    _add_product(home, page, "Bolt Cutters", "2")

    home.open_cart()
    cart = CartPage(page)
    cart.expect_loaded(2)
    lines = cart.lines()
    assert sorted(l.title for l in lines) == ["Bolt Cutters", "Pliers"]

    wrong_lines = [l for l in lines if l.line_price != l.unit_price * l.quantity]
    assert not wrong_lines, f"line price != unit price x quantity: {wrong_lines}"
    expected_total = sum((l.unit_price * l.quantity for l in lines), start=parse_money("0"))
    assert cart.total_amount() == expected_total
