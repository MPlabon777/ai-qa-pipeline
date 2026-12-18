"""Restful-booker API tests.

Expected behaviour comes from the official docs:
https://restful-booker.herokuapp.com/apidoc/index.html
(CreateBooking -> 200, GetBooking -> 200, UpdateBooking/PartialUpdateBooking need
a token cookie or Basic auth, DeleteBooking -> 201 Created.)
A failing assertion here means the API deviates from its documented contract.
"""
import time

import pytest

from api.conftest import booking_payload, delete_booking

pytestmark = pytest.mark.api

RESPONSE_BUDGET_S = 5.0
BOOKING_FIELDS = {
    "firstname": str,
    "lastname": str,
    "totalprice": int,
    "depositpaid": bool,
    "bookingdates": dict,
}


def assert_booking_schema(body: dict, where: str) -> None:
    for field, typ in BOOKING_FIELDS.items():
        assert field in body, f"{where}: field '{field}' missing from booking, docs list it as required"
        assert isinstance(body[field], typ), (
            f"{where}: '{field}' is {type(body[field]).__name__} ({body[field]!r}), docs say {typ.__name__}"
        )
    for field in ("checkin", "checkout"):
        assert isinstance(body["bookingdates"].get(field), str), (
            f"{where}: bookingdates.{field} missing or not a date string: {body['bookingdates']!r}"
        )


def test_create_booking_returns_documented_schema(http, rb_url, booking):
    booking_id, payload = booking
    start = time.perf_counter()
    r = http.get(f"{rb_url}/booking/{booking_id}")
    elapsed = time.perf_counter() - start
    assert r.status_code == 200, f"GET /booking/{booking_id} returned {r.status_code}, docs say 200"
    assert elapsed < RESPONSE_BUDGET_S, (
        f"GET /booking/{booking_id} took {elapsed:.2f}s, budget is {RESPONSE_BUDGET_S}s"
    )
    body = r.json()
    assert_booking_schema(body, f"GET /booking/{booking_id}")
    assert body == payload, f"GET /booking/{booking_id} returned {body!r}, expected the created payload {payload!r}"


def test_booking_crud_round_trip(http, rb_url, rb_token, booking):
    booking_id, _ = booking
    url = f"{rb_url}/booking/{booking_id}"
    auth = {"token": rb_token}

    updated = booking_payload(firstname="Updated", totalprice=999, depositpaid=False)
    r = http.put(url, json=updated, cookies=auth)
    assert r.status_code == 200, f"PUT /booking/{booking_id} with token returned {r.status_code}, docs say 200"
    assert r.json() == updated, f"PUT /booking/{booking_id} response {r.json()!r} does not echo the update {updated!r}"

    r = http.patch(url, json={"lastname": "Patched"}, cookies=auth)
    assert r.status_code == 200, f"PATCH /booking/{booking_id} with token returned {r.status_code}, docs say 200"
    assert r.json()["lastname"] == "Patched", f"PATCH did not change lastname: {r.json()!r}"
    assert r.json()["firstname"] == "Updated", f"PATCH changed fields it was not given: {r.json()!r}"

    r = http.delete(url, cookies=auth)
    assert r.status_code == 201, f"DELETE /booking/{booking_id} returned {r.status_code}, docs say 201 Created"

    r = http.get(url)
    assert r.status_code == 404, f"GET /booking/{booking_id} after DELETE returned {r.status_code}, expected 404"


def test_update_and_delete_require_auth(http, rb_url, booking):
    booking_id, payload = booking
    url = f"{rb_url}/booking/{booking_id}"

    r = http.put(url, json=booking_payload(firstname="Hacker"))
    assert r.status_code in (401, 403), (
        f"PUT /booking/{booking_id} without token returned {r.status_code}, expected 401/403 (docs: auth required)"
    )
    r = http.delete(url)
    assert r.status_code in (401, 403), (
        f"DELETE /booking/{booking_id} without token returned {r.status_code}, expected 401/403 (docs: auth required)"
    )
    r = http.get(url)
    assert r.status_code == 200 and r.json() == payload, (
        f"booking {booking_id} changed or vanished after unauthenticated PUT/DELETE: {r.status_code} {r.text[:200]}"
    )


def test_get_unknown_booking_returns_404(http, rb_url):
    r = http.get(f"{rb_url}/booking/999999999")
    assert r.status_code == 404, f"GET /booking/999999999 (non-existent) returned {r.status_code}, expected 404"


def _json_or_empty(r) -> dict:
    """Body as a dict, or {} if it isn't JSON, so a bad body can't hide the real assertion."""
    try:
        body = r.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def test_create_booking_missing_required_fields_returns_400(http, rb_url, rb_token):
    r = http.post(f"{rb_url}/booking", json={"firstname": "OnlyFirstName"})
    if r.ok:  # don't leave junk behind if the API accepts it
        delete_booking(http, rb_url, rb_token, _json_or_empty(r).get("bookingid"))
    assert r.status_code == 400, (
        f"POST /booking without required fields (lastname, totalprice, depositpaid, bookingdates) "
        f"returned {r.status_code}, expected 400 Bad Request (a 5xx means unhandled server error)"
    )


@pytest.mark.parametrize(
    "case, overrides",
    [
        ("checkout_before_checkin", {"bookingdates": {"checkin": "2027-01-10", "checkout": "2027-01-01"}}),
        ("non_numeric_totalprice", {"totalprice": "abc"}),
    ],
)
def test_create_booking_rejects_invalid_values(http, rb_url, rb_token, case, overrides):
    payload = booking_payload(**overrides)
    r = http.post(f"{rb_url}/booking", json=payload)
    stored = None
    if r.ok:
        body = _json_or_empty(r)
        stored = body.get("booking")
        delete_booking(http, rb_url, rb_token, body.get("bookingid"))
    assert 400 <= r.status_code < 500, (
        f"POST /booking with invalid data ({case}: {overrides}) returned {r.status_code} and stored "
        f"{stored!r}; expected a 4xx validation error (docs: totalprice is a Number, checkout follows checkin)"
    )
