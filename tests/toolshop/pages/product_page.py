from playwright.sync_api import Page, expect


class ProductPage:
    """Product detail page."""

    ADDED_TOAST = "Product added to shopping cart."

    def __init__(self, page: Page):
        self.page = page
        self.name = page.locator('[data-test="product-name"]')
        self.unit_price = page.locator('[data-test="unit-price"]')
        self.description = page.locator('[data-test="product-description"]')
        self.quantity = page.locator('[data-test="quantity"]')
        self.increase_quantity = page.locator('[data-test="increase-quantity"]')
        self.add_to_cart_button = page.locator('[data-test="add-to-cart"]')
        self.cart_quantity = page.locator('[data-test="cart-quantity"]')
        self.added_toast = page.get_by_text(self.ADDED_TOAST)

    def expect_loaded(self, product_name: str) -> None:
        expect(self.name).to_have_text(product_name)

    def add_to_cart(self) -> None:
        self.add_to_cart_button.click()
