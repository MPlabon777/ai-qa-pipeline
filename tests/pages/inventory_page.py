import re

from playwright.sync_api import Page, expect


class InventoryPage:
    """Product listing page shown after login."""

    SORT_NAME_AZ = "az"
    SORT_NAME_ZA = "za"
    SORT_PRICE_LOW_HIGH = "lohi"
    SORT_PRICE_HIGH_LOW = "hilo"

    def __init__(self, page: Page):
        self.page = page
        self.title = page.locator('[data-test="title"]')
        self.items = page.locator('[data-test="inventory-item"]')
        self.item_names = page.locator('[data-test="inventory-item-name"]')
        self.item_prices = page.locator('[data-test="inventory-item-price"]')
        self.sort_select = page.locator('[data-test="product-sort-container"]')
        self.cart_link = page.locator('[data-test="shopping-cart-link"]')
        self.cart_badge = page.locator('[data-test="shopping-cart-badge"]')
        self.menu_button = page.get_by_role("button", name="Open Menu")
        self.logout_link = page.locator('[data-test="logout-sidebar-link"]')

    def expect_loaded(self, timeout: float | None = None) -> None:
        expect(self.page).to_have_url(re.compile(r".*/inventory\.html"), timeout=timeout)
        expect(self.title).to_have_text("Products", timeout=timeout)

    def sort_by(self, value: str) -> None:
        self.sort_select.select_option(value)

    def names(self) -> list[str]:
        return self.item_names.all_inner_texts()

    def prices(self) -> list[float]:
        return [float(p.replace("$", "")) for p in self.item_prices.all_inner_texts()]

    @staticmethod
    def _slug(product_name: str) -> str:
        return product_name.lower().replace(" ", "-")

    def add_to_cart(self, product_name: str) -> None:
        self.page.locator(f'[data-test="add-to-cart-{self._slug(product_name)}"]').click()

    def remove_from_cart(self, product_name: str) -> None:
        self.page.locator(f'[data-test="remove-{self._slug(product_name)}"]').click()

    def open_cart(self) -> None:
        self.cart_link.click()

    def logout(self) -> None:
        self.menu_button.click()
        self.logout_link.click()
