"""Toolshop (practicesoftwaretesting.com) API tests.

Runs against TOOLSHOP_API_URL (default: the planted-bug instance). Every test here
passes on the clean twin https://api.practicesoftwaretesting.com, so a failure on
the with-bugs instance is a real defect. Contract: https://api.practicesoftwaretesting.com/api/documentation
"""
import time

import pytest

pytestmark = pytest.mark.api

# The public clean instance is slow (often 2-10s per call), so the budget is generous.
RESPONSE_BUDGET_S = 15.0
UNKNOWN_PRODUCT_ID = "01ZZZZZZZZZZZZZZZZZZZZZZZZ"
UNKNOWN_BRAND_ID = "99999999"
PAGINATION_KEYS = ("current_page", "data", "from", "last_page", "per_page", "to", "total")


def get_json(http, url, **kwargs):
    r = http.get(url, **kwargs)
    assert r.status_code == 200, f"GET {url} returned {r.status_code}, expected 200: {r.text[:200]}"
    return r.json()


def test_products_list_schema_and_response_time(http, toolshop_url):
    start = time.perf_counter()
    r = http.get(f"{toolshop_url}/products")
    elapsed = time.perf_counter() - start
    assert r.status_code == 200, f"GET /products returned {r.status_code}, expected 200"
    assert elapsed < RESPONSE_BUDGET_S, f"GET /products took {elapsed:.2f}s, budget is {RESPONSE_BUDGET_S}s"
    body = r.json()
    missing = [k for k in PAGINATION_KEYS if k not in body]
    assert not missing, f"GET /products is missing pagination keys {missing}"
    assert body["data"], "GET /products returned no products"
    for product in body["data"]:
        where = f"GET /products product id={product.get('id')!r}"
        assert isinstance(product.get("name"), str) and product["name"], f"{where}: name missing/not a string"
        assert isinstance(product.get("price"), (int, float)) and not isinstance(product["price"], bool), (
            f"{where}: price is {product.get('price')!r}, expected a number"
        )
        for flag in ("is_rental", "is_location_offer", "is_eco_friendly"):
            assert isinstance(product.get(flag), bool), (
                f"{where}: '{flag}' is {type(product.get(flag)).__name__} ({product.get(flag)!r}), "
                f"API contract says boolean"
            )
        for rel in ("brand", "category"):
            assert isinstance(product.get(rel), dict) and "id" in product[rel], (
                f"{where}: embedded '{rel}' object missing or has no id"
            )


def test_pagination_is_consistent(http, toolshop_url):
    page1 = get_json(http, f"{toolshop_url}/products?page=1")
    page2 = get_json(http, f"{toolshop_url}/products?page=2")
    for page, body in ((1, page1), (2, page2)):
        assert body["current_page"] == page, f"GET /products?page={page} reports current_page={body['current_page']}"
        assert body["from"] is not None and body["to"] is not None, (
            f"GET /products?page={page} returned an empty page (from={body['from']}, to={body['to']})")
        expected = body["to"] - body["from"] + 1
        assert len(body["data"]) == expected, (
            f"GET /products?page={page}: from={body['from']} to={body['to']} implies {expected} items, got {len(body['data'])}"
        )
        assert len(body["data"]) <= body["per_page"], f"page {page} has more items than per_page={body['per_page']}"
    assert page2["from"] == page1["to"] + 1, f"page 2 starts at {page2['from']}, expected {page1['to'] + 1}"
    overlap = {p["id"] for p in page1["data"]} & {p["id"] for p in page2["data"]}
    assert not overlap, f"products {overlap} appear on both page 1 and page 2"
    beyond = get_json(http, f"{toolshop_url}/products?page={page1['last_page'] + 1}")
    assert beyond["data"] == [], f"page past last_page returned {len(beyond['data'])} products, expected none"


def test_search_and_filters_return_matching_products(http, toolshop_url):
    catalog_total = get_json(http, f"{toolshop_url}/products")["total"]

    found = get_json(http, f"{toolshop_url}/products/search", params={"q": "pliers"})["data"]
    assert found, "GET /products/search?q=pliers returned no results, catalogue contains pliers"
    wrong = [p["name"] for p in found if "pliers" not in p["name"].lower()]
    assert not wrong, f"search q=pliers returned non-matching products {wrong}"

    # A seeded brand, not brands[0]: visitors can create brands on the public API.
    brands = get_json(http, f"{toolshop_url}/brands")
    brand_id = next((b["id"] for b in brands if b["name"] in ("ForgeFlex Tools", "Brand name 1")), brands[0]["id"])
    by_brand = get_json(http, f"{toolshop_url}/products", params={"by_brand": brand_id})
    wrong = [p["name"] for p in by_brand["data"] if p["brand"]["id"] != brand_id]
    assert not wrong, f"by_brand={brand_id} returned products of other brands: {wrong}"
    assert by_brand["total"] <= catalog_total, (
        f"by_brand={brand_id} reports total={by_brand['total']}, more than the whole catalogue ({catalog_total}); "
        f"a filter can never return more products than exist"
    )


def test_unknown_product_id_returns_404(http, toolshop_url):
    r = http.get(f"{toolshop_url}/products/{UNKNOWN_PRODUCT_ID}")
    assert r.status_code == 404, (
        f"GET /products/{UNKNOWN_PRODUCT_ID} (non-existent id) returned {r.status_code}, expected 404; "
        f"body: {r.text[:120]}"
    )


def test_users_me_requires_auth_and_hides_password(http, toolshop_url, toolshop_token):
    r = http.get(f"{toolshop_url}/users/me")
    assert r.status_code == 401, f"GET /users/me without token returned {r.status_code}, expected 401"

    r = http.get(f"{toolshop_url}/users/me", headers={"Authorization": f"Bearer {toolshop_token}"})
    assert r.status_code == 200, f"GET /users/me with valid token returned {r.status_code}, expected 200"
    me = r.json()
    assert me.get("email") == "customer2@practicesoftwaretesting.com", f"GET /users/me returned another user: {me.get('email')!r}"
    assert "password" not in me, (
        "GET /users/me exposes the 'password' field (hash) in the response; it must never be returned"
    )


def test_delete_brand_requires_auth(http, toolshop_url):
    # Non-existent id so nothing can be deleted even if auth is broken.
    r = http.delete(f"{toolshop_url}/brands/{UNKNOWN_BRAND_ID}")
    assert r.status_code == 401, (
        f"DELETE /brands/{UNKNOWN_BRAND_ID} without a token returned {r.status_code} ({r.text[:100]}), "
        f"expected 401: authentication must be checked before validation/lookup"
    )
