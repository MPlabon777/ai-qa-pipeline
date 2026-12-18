from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

_NAMES_JS = """prev => {
  const names = [...document.querySelectorAll('[data-test="product-name"]')]
      .map(e => e.innerText.trim());
  return names.length > 0 && JSON.stringify(names) !== JSON.stringify(prev);
}"""


class BotCheckBlocked(Exception):
    """The site showed a bot-protection page (e.g. Cloudflare) instead of the store."""


class HomePage:
    """Product overview: listing, search, sort, filters and top navigation."""

    def __init__(self, page: Page, base_url: str):
        self.page = page
        self.base_url = base_url
        self.product_cards = page.locator('a[data-test^="product-"]')
        self.product_names = page.locator('[data-test="product-name"]')
        self.product_prices = page.locator('[data-test="product-price"]')
        self.sort_select = page.locator('[data-test="sort"]')
        self.search_input = page.locator('[data-test="search-query"]')
        self.search_button = page.locator('[data-test="search-submit"]')
        self.search_caption = page.locator('[data-test="search-caption"]')
        self.no_results = page.locator('[data-test="no-results"]')
        self.categories_menu = page.locator('[data-test="nav-categories"]')
        self.category_menu_items = page.locator(
            '[data-test="nav-categories"] ~ ul.dropdown-menu a.dropdown-item'
        )
        self.nav_home = page.locator('[data-test="nav-home"]')
        self.nav_contact = page.locator('[data-test="nav-contact"]')
        self.nav_sign_in = page.locator('[data-test="nav-sign-in"]')
        self.nav_cart = page.locator('[data-test="nav-cart"]')
        self.cart_quantity = page.locator('[data-test="cart-quantity"]')
        self.next_page_button = page.get_by_role("button", name="Page-2")
        # Cloudflare shows this to some networks (often cloud CI runners). We report it; we never try to get past it.
        self.bot_check = page.get_by_text("Performing security verification")

    def open(self) -> "HomePage":
        self.page.goto(self.base_url + "/")
        self.expect_loaded()
        return self

    def expect_loaded(self) -> None:
        expect(self.product_names.first.or_(self.bot_check)).to_be_visible()
        if self.bot_check.is_visible():
            raise BotCheckBlocked(
                f"{self.base_url} answered with a bot-protection check instead of the store; "
                "this network is blocked (common on cloud CI runners). Run the UI suite from a normal connection."
            )
        expect(self.product_names.first).to_be_visible()

    # --- reading the listing ------------------------------------------------
    def names(self) -> list[str]:
        return [n.strip() for n in self.product_names.all_inner_texts()]

    def prices(self) -> list[str]:
        return [p.strip() for p in self.product_prices.all_inner_texts()]

    def wait_for_listing_change(self, before: list[str], timeout: float = 10_000) -> list[str]:
        """Wait until the rendered product names differ from `before`.

        Condition-based (no sleeps). If nothing changes within `timeout` the
        current names are returned so the caller's assertion explains the bug.
        """
        try:
            self.page.wait_for_function(_NAMES_JS, arg=before, timeout=timeout)
        except PlaywrightTimeoutError:
            pass
        return self.names()

    # --- actions -------------------------------------------------------------
    def sort_by(self, label: str) -> list[str]:
        before = self.names()
        self.sort_select.select_option(label=label)
        return self.wait_for_listing_change(before)

    def search(self, term: str) -> None:
        self.search_input.fill(term)
        self.search_button.click()
        expect(self.search_caption).to_contain_text(term)

    def filter_by_category(self, label: str) -> list[str]:
        before = self.names()
        self.page.get_by_label(label, exact=True).check()
        return self.wait_for_listing_change(before)

    def _listed(self, name: str):
        """The product's name link, searching for it first if it isn't on the current page
        (anyone can add products to the public catalogue, which shifts the default order)."""
        link = self.product_names.get_by_text(name, exact=True)
        if link.count() == 0:
            self.search(name)
        expect(link.first).to_be_visible()
        return link.first

    def open_product(self, name: str) -> None:
        self._listed(name).click()

    def card_price(self, name: str) -> str:
        self._listed(name)
        card = self.product_cards.filter(
            has=self.page.locator('[data-test="product-name"]').get_by_text(name, exact=True)
        )
        return card.locator('[data-test="product-price"]').inner_text().strip()

    def go_home(self) -> None:
        self.nav_home.click()
        self.expect_loaded()

    def open_cart(self) -> None:
        self.nav_cart.click()
