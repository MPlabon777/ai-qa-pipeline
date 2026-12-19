"""Unit tests for `qa-ai scan`'s checks and report. No network, no browser.

Run: python -m pytest tests/unit --confcutdir=tests/unit -q
"""
import pytest

from qa_ai import __main__ as cli
from qa_ai import scan
from qa_ai.config import Area, Config
from qa_ai.scan import (Case, Page, ScanSetupError, clean, label, link_cases, normalise_start, page_cases,
                        same_site, site_cases)
from qa_ai.scoring import score
from qa_ai.triage import _offline_one, parse_junit

GOOD = {"title": "Home - Shop", "lang": "en", "description": "We sell tools", "h1": ["Tools"], "textLength": 900,
        "links": [], "brokenImages": [], "noAlt": [], "unnamedLinks": [], "unnamedButtons": 0,
        "unlabelledFields": [], "overflow": 0, "loadMs": 1200}


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QA_AI_OFFLINE", "1")


def _page(**snap):
    return Page(url="https://shop.test/about", path="/about", status=200, snap={**GOOD, **snap})


def _failed(cases):
    return {c.check: c.message for c in cases if not c.ok}


# ---------------------------------------------------------------- addresses
def test_start_address_is_normalised_and_bad_ones_refused():
    assert normalise_start("example.com") == "https://example.com/"
    assert normalise_start(" http://Example.com/a#top ") == "http://example.com/a"
    assert normalise_start("localhost:8080/app") == "https://localhost:8080/app"
    for bad in ("ftp://x.com", "javascript:alert(1)", "https://"):
        with pytest.raises(ScanSetupError):
            normalise_start(bad)


def test_page_keys_keep_paths_and_hash_routes_but_drop_anchors():
    assert clean("https://a.com/x/#top") == "https://a.com/x/"          # anchor: same page
    assert clean("https://a.com/x") != clean("https://a.com/x/")        # /x and /x/ can differ on a server
    assert clean("https://a.com/#/contact") == "https://a.com/#/contact"  # single-page-app route
    assert clean("https://a.com/index.html") == clean("https://a.com/") and clean("https://a.com/b/index.php") == "https://a.com/b/"
    assert label("https://a.com/p?id=2#!/shop") == "/p?id=2#!/shop"


def test_only_the_same_site_is_crawled():
    assert same_site("https://www.shop.test/a", "https://shop.test/")
    assert not same_site("https://evil.test/shop.test", "https://shop.test/")
    assert not same_site("mailto:a@shop.test", "https://shop.test/")


# ---------------------------------------------------------------- page checks
def test_a_healthy_page_passes_every_check():
    assert _failed(page_cases(_page(), budget_s=8)) == {}


def test_each_problem_fails_its_own_check():
    cases = page_cases(_page(title="", description="", lang="", h1=[], brokenImages=["/a.png"], noAlt=["/b.png"],
                             unnamedLinks=["/c"], unnamedButtons=2, unlabelledFields=["email"], loadMs=9500),
                       budget_s=8)
    failed = _failed(cases)
    assert set(failed) == {"has_title", "meta_description", "a11y_page_language", "one_main_heading", "images_load",
                           "a11y_image_alt_text", "a11y_link_names", "a11y_button_names", "a11y_form_labels",
                           "loads_fast"}
    assert "1 broken: /a.png" in failed["images_load"] and "9.5 s" in failed["loads_fast"]


@pytest.mark.parametrize("snap, status, expect", [
    ({}, 500, "HTTP 500"),
    ({"title": "404 - Page Not Found"}, 200, "error/not-found screen"),     # soft 404 in a single-page app
    ({"h1": ["Page not found"]}, 200, "error/not-found screen"),
    ({"textLength": 3}, 200, "blank"),
])
def test_broken_pages_are_caught(snap, status, expect):
    pg = _page(**snap)
    pg.status = status
    assert expect in _failed(page_cases(pg, 8))["page_loads"]


def test_login_protected_page_is_skipped_not_failed():
    pg = _page()
    pg.status = 401
    (case,) = page_cases(pg, 8)
    assert case.ok and "sign-in" in case.skipped


def test_unreachable_page_is_an_environment_problem():
    pg = Page(url="https://shop.test/", path="/", error="page could not be opened: net::ERR_NAME_NOT_RESOLVED")
    (case,) = page_cases(pg, 8)
    assert case.error and not case.ok


# ---------------------------------------------------------------- site checks
def test_site_checks_soft_404_sitemap_titles_https():
    pages = [_page(), Page(url="https://shop.test/b", path="/b", status=200, snap={**GOOD})]
    cases = site_cases(pages, "http://shop.test/", "http://shop.test/", (200, "https://shop.test/missing"),
                       (200, "text/html", b"<!doctype html><html>"))
    failed = _failed(cases)
    assert set(failed) == {"uses_https", "missing_page_404", "sitemap", "unique_titles"}
    assert "soft 404" in failed["missing_page_404"] and "web page instead" in failed["sitemap"]

    ok = site_cases(pages[:1], "https://shop.test/", "https://shop.test/", (404, "u"),
                    (200, "application/xml", b"<?xml version='1.0'?><urlset>"))
    assert _failed(ok) == {}


def test_a_broken_link_is_reported_once_with_the_pages_that_link_to_it():
    links = {"https://s.test/gone": {"/", "/a", "/b"}, "https://s.test/ok": {"/"}, "https://s.test/oops": {"/", "/a"}}
    visited = {"https://s.test/": "/", "https://s.test/a": "/a", "https://s.test/oops": "/oops"}
    cases = [Case("pages", "page_loads", "/oops", ok=False, message="AssertionError: error/not-found screen")]
    out = link_cases(links, {"https://s.test/gone": 404, "https://s.test/ok": 200}, cases, visited, checked=2)
    assert [(c.check, c.target, c.ok) for c in out] == [("link_works", "/gone", False)]
    assert "404" in out[0].message and "linked from 3 page(s): /, /a, /b" in out[0].message
    # the scanned error page gets "linked from" added instead of a second finding
    assert "linked from 2 page(s)" in cases[0].message and "linked from 2 page(s): /, /a" in cases[0].details

    healthy = link_cases({"https://s.test/ok": {"/"}}, {"https://s.test/ok": 200}, [], visited, checked=1)
    assert [(c.target, c.ok) for c in healthy] == [("site", True)]


# ---------------------------------------------------------------- report: JUnit -> triage
def test_scan_report_round_trips_into_triage(tmp_path):
    cases = [Case("pages", "page_loads", "/", url="https://shop.test/"),
             Case("pages", "images_load", "/", ok=False, url="https://shop.test/", message="AssertionError: 1 broken"),
             Case("pages", "page_loads", "/down", ok=False, error=True, url="https://shop.test/down",
                  message="page could not be opened: net::ERR_CONNECTION_REFUSED"),
             Case("pages", "page_loads", "/admin", skipped="page needs a sign-in (HTTP 401) - not scanned")]
    path = tmp_path / "scan-junit.xml"
    assert scan.write_junit(cases, path, "shop.test") == {"tests": 4, "failures": 1, "errors": 1}
    failures, stats, _ = parse_junit(path)
    assert (stats["total"], stats["failed"], stats["skipped"], stats["passed"]) == (4, 2, 1, 1)
    cats = {f.name: _offline_one(f).category for f in failures}
    assert cats == {"images_load[/]": "product_bug", "page_loads[/down]": "environment"}
    bug = next(f for f in failures if f.name == "images_load[/]")
    assert "Open https://shop.test/ in a browser" in _offline_one(bug).jira_description


def test_page_address_cannot_pull_a_cosmetic_check_into_a_high_risk_area():
    cfg = Config(areas=[Area("account & security", 5, ["auth", "login"])])
    scan.add_scan_defaults(cfg)
    s = score("scan.seo::meta_description[/basic_auth]", "meta_description[/basic_auth]",
              "https://shop.test/basic_auth", "AssertionError", "x", "product_bug", 0.6, cfg, None)
    assert s.area == "search visibility" and s.severity == "S4"
    broken = score("scan.pages::page_loads[/]", "page_loads[/]", "https://shop.test/", "AssertionError", "x",
                   "product_bug", 0.6, cfg, None)
    assert broken.area == "broken pages & links" and broken.suite == "Pages"


def test_bad_address_exits_3_with_a_clear_message(capsys):
    assert cli.main(["scan", "ftp://nope", "--offline"]) == 3
    assert "not a website address" in capsys.readouterr().err


# ---------------------------------------------------------------- regressions from code review
def test_a_long_page_that_mentions_404_is_not_an_error_page():
    assert _failed(page_cases(_page(title="How to fix 404 errors", textLength=4000), 8)) == {}
    assert "page_loads" in _failed(page_cases(_page(title="404 Not Found", textLength=200), 8))


def test_a_link_that_could_not_be_checked_is_not_reported_broken():
    out = link_cases({"https://s.test/x": {"/"}}, {"https://s.test/x": 0}, [], {}, checked=1)
    assert [(c.target, c.ok) for c in out] == [("site", True)] and "could not be checked" in out[0].details


def test_planted_control_characters_cannot_break_the_report(tmp_path):
    path = tmp_path / "j.xml"
    scan.write_junit([Case("pages", "no_js_errors", "/a\x01", ok=False, message="AssertionError: boom\x07\ud800")],
                     path, "s.test")
    failures, stats, _ = parse_junit(path)
    assert stats["failed"] == 1 and "boom" in failures[0].message


def test_http_and_www_variants_are_one_page_and_risky_links_are_recognised():
    assert scan.canon("http://www.s.test/a#top", "https://s.test/") == "https://s.test/a"
    for risky in ("/logout", "/account/sign-out", "/?add-to-cart=12", "/item?action=delete", "/unsubscribe"):
        assert scan.UNSAFE.search(risky), risky
    assert not scan.UNSAFE.search("/products/remote-control-car")


def test_skipped_pages_and_query_variants_do_not_count_against_the_site():
    pg = Page(url="https://s.test/feed", path="/feed", status=200, skip="not a web page (application/rss+xml)")
    (case,) = page_cases(pg, 8)
    assert case.ok and case.skipped
    pages = [_page(), Page(url="https://s.test/about?page=2", path="/about?page=2", status=200, snap={**GOOD})]
    assert "unique_titles" not in {c.check for c in site_cases(pages, "https://s.test/", "https://s.test/",
                                                                (404, "u"), (0, "", b""))}
