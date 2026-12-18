"""Fixtures for API tests.

Env vars:
    RESTFUL_BOOKER_URL   default https://restful-booker.herokuapp.com
    TOOLSHOP_API_URL     default https://api-with-bugs.practicesoftwaretesting.com
                         (clean twin: https://api.practicesoftwaretesting.com)
    API_TIMEOUT_S        per-request network timeout, default 30
"""
import os

import pytest
import requests

DEFAULT_TIMEOUT_S = float(os.environ.get("API_TIMEOUT_S", "30"))

RB_ADMIN = {"username": "admin", "password": "password123"}
# customer2 is used instead of customer@: the shared customer@ account is often
# locked out on the public with-bugs instance by other users' failed logins.
TOOLSHOP_USER = {"email": "customer2@practicesoftwaretesting.com", "password": "welcome01"}


class TimeoutSession(requests.Session):
    """requests.Session that always applies a timeout and asks for JSON."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT_S):
        super().__init__()
        self.timeout = timeout
        self.headers.update({"Accept": "application/json"})

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        return super().request(method, url, **kwargs)


@pytest.fixture(scope="session")
def http():
    with TimeoutSession() as session:
        yield session


@pytest.fixture(scope="session")
def rb_url() -> str:
    return os.environ.get("RESTFUL_BOOKER_URL", "https://restful-booker.herokuapp.com").rstrip("/")


@pytest.fixture(scope="session")
def toolshop_url() -> str:
    return os.environ.get(
        "TOOLSHOP_API_URL", "https://api-with-bugs.practicesoftwaretesting.com"
    ).rstrip("/")


@pytest.fixture(scope="session")
def rb_token(http, rb_url) -> str:
    r = http.post(f"{rb_url}/auth", json=RB_ADMIN)
    assert r.status_code == 200, f"POST /auth returned {r.status_code}, expected 200"
    token = r.json().get("token")
    assert token, f"POST /auth with valid admin credentials returned no token: {r.text[:200]}"
    return token


@pytest.fixture(scope="session")
def toolshop_token(http, toolshop_url) -> str:
    r = http.post(f"{toolshop_url}/users/login", json=TOOLSHOP_USER)
    assert r.status_code == 200, (
        f"POST /users/login with seeded customer returned {r.status_code}, expected 200: {r.text[:200]}"
    )
    token = r.json().get("access_token")
    assert token, f"POST /users/login returned no access_token: {r.text[:200]}"
    return token


def booking_payload(**overrides) -> dict:
    payload = {
        "firstname": "ApiTest",
        "lastname": "Pipeline",
        "totalprice": 123,
        "depositpaid": True,
        "bookingdates": {"checkin": "2027-01-01", "checkout": "2027-01-05"},
        "additionalneeds": "Breakfast",
    }
    payload.update(overrides)
    return payload


def delete_booking(http, rb_url, token, booking_id) -> None:
    """Best-effort cleanup; 404/405 means it is already gone."""
    if booking_id is None:
        return
    http.delete(f"{rb_url}/booking/{booking_id}", cookies={"token": token})


@pytest.fixture
def booking(http, rb_url, rb_token):
    """A booking created for the test and deleted afterwards. Yields (id, payload)."""
    payload = booking_payload()
    r = http.post(f"{rb_url}/booking", json=payload)
    assert r.status_code == 200, f"fixture setup: POST /booking returned {r.status_code}, docs say 200"
    booking_id = r.json()["bookingid"]
    yield booking_id, payload
    delete_booking(http, rb_url, rb_token, booking_id)
