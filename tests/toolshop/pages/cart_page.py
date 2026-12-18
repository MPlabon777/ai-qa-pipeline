from dataclasses import dataclass
from decimal import Decimal

from playwright.sync_api import Page, expect

from .money import parse_money


@dataclass
class CartLine:
    title: str
    quantity: int
    unit_price: Decimal
    line_price: Decimal


class CartPage:
    """Checkout step 1: the cart table."""

    def __init__(self, page: Page):
        self.page = page
        self.rows = page.locator("tbody tr").filter(has=page.locator('[data-test="product-title"]'))
        self.total = page.locator('[data-test="cart-total"]')
        self.proceed_button = page.locator('[data-test="proceed-1"]')

    def expect_loaded(self, line_count: int) -> None:
        expect(self.proceed_button).to_be_visible()
        expect(self.rows).to_have_count(line_count)

    def lines(self) -> list[CartLine]:
        result = []
        for row in self.rows.all():
            result.append(
                CartLine(
                    title=row.locator('[data-test="product-title"]').inner_text().strip(),
                    quantity=int(row.locator('[data-test="product-quantity"]').input_value()),
                    unit_price=parse_money(row.locator('[data-test="product-price"]').inner_text()),
                    line_price=parse_money(row.locator('[data-test="line-price"]').inner_text()),
                )
            )
        return result

    def total_amount(self) -> Decimal:
        return parse_money(self.total.inner_text())
