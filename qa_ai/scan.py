"""`qa-ai scan <url>`: test any website without writing tests.

Crawls the site in a real browser (Playwright, read-only), runs general checks on each page, and writes a
JUnit XML report that the normal triage turns into the risk-ranked report and release verdict.

Checks per page: loads without an HTTP error or an "error page" look, no JavaScript errors, images load,
links work, title / one main heading / meta description, basic accessibility (lang, image alt text,
named links and buttons, labelled form fields), fits a phone screen, load time.
Site checks: HTTPS, a missing page answers 404, sitemap.xml, unique page titles.

Read-only by design: it only opens pages and follows links on the same site. It never submits forms, clicks
buttons, logs in or sends data, never follows links to other sites, honours robots.txt for every page except
the one you named, waits between requests, and stops at a bot-protection page instead of trying to pass it.
"""
from __future__ import annotations

import re
import secrets
import time
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

from .config import Area, Config, Suite

UA = "qa-ai-scan (+https://github.com/MPlabon777/ai-qa-pipeline)"
DOWNLOAD_EXT = re.compile(r"\.(pdf|zip|rar|7z|gz|tar|docx?|xlsx?|pptx?|csv|json|xml|txt|apk|exe|dmg|msi|"
                          r"png|jpe?g|gif|webp|svg|ico|mp[34]|webm|mov|avi)$", re.I)
ERROR_PAGE = re.compile(r"\b(404|page not found|not found|page doesn.t exist|error 50\d)\b", re.I)
# GET links that change something (log out, add to cart, delete...): never opened, so the scan stays read-only.
UNSAFE = re.compile(r"log-?out|sign-?out|log_out|\bdelete\b|\bremove\b|unsubscribe|add-to-cart|add_to_cart|"
                    r"/cart/add|empty-?cart|[?&]action=|[?&]do=", re.I)
CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
BOT_WALL = re.compile(r"Just a moment|Performing security verification|Checking your browser|Attention Required|"
                      r"cf-challenge|Verify you are human", re.I)

# Scan checks are scored by these, whatever your qa-ai.toml says about your own test suites.
SCAN_SUITES = [Suite("Pages", ["scan.pages::*"]), Suite("Links", ["scan.links::*"]),
               Suite("SEO", ["scan.seo::*"]), Suite("Accessibility", ["scan.a11y::*"]),
               Suite("Mobile", ["scan.mobile::*"]), Suite("Site", ["scan.site::*"])]
SCAN_AREAS = [
    Area("broken pages & links", 4, ["page_loads", "link_works"]),
    Area("phone layout", 2, ["fits_phone_screen"]),
    Area("page content", 2, ["images_load", "no_js_errors"]),
    Area("accessibility", 2, ["a11y_"]),
    Area("speed", 2, ["loads_fast"]),
    Area("search visibility", 1, ["has_title", "one_main_heading", "meta_description", "unique_titles",
                                  "missing_page_404", "sitemap", "uses_https"]),
]

SNAPSHOT_JS = r"""() => {
  const txt = el => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const named = el => !!((el.getAttribute('aria-label') || el.getAttribute('title') || txt(el)).trim()
      || el.getAttribute('aria-labelledby') || [...el.querySelectorAll('img[alt]')].some(i => i.alt.trim())
      || el.querySelector('svg title'));
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const labelled = el => el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.getAttribute('title')
      || el.closest('label') || (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`));
  const imgs = [...document.images];
  const short = s => (s || '').slice(0, 120);
  return {
    title: document.title.trim(),
    lang: document.documentElement.getAttribute('lang') || '',
    description: (document.querySelector('meta[name="description"]') || {}).content || '',
    h1: [...document.querySelectorAll('h1')].filter(vis).map(txt).slice(0, 5),
    textLength: txt(document.body || document.documentElement).length,
    links: [...document.querySelectorAll('a[href]')].map(a => a.href),
    brokenImages: imgs.filter(i => i.complete && i.naturalWidth === 0 && (i.currentSrc || i.src)
                                   && vis(i)).map(i => short(i.currentSrc || i.src)),
    noAlt: imgs.filter(i => !i.hasAttribute('alt') && vis(i)).map(i => short(i.currentSrc || i.src)),
    unnamedLinks: [...document.querySelectorAll('a[href]')].filter(a => vis(a) && !named(a)).map(a => short(a.href)),
    unnamedButtons: [...document.querySelectorAll('button,[role=button]')].filter(b => vis(b) && !named(b)).length,
    unlabelledFields: [...document.querySelectorAll('input,select,textarea')].filter(f => vis(f)
        && !['hidden','submit','button','reset','image'].includes((f.type || '').toLowerCase()) && !labelled(f))
        .map(f => f.name || f.id || f.type || f.tagName.toLowerCase()).slice(0, 10),
    overflow: Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0)
              - window.innerWidth,
    loadMs: (() => { const n = performance.getEntriesByType('navigation')[0];
                     return n && n.loadEventEnd > 0 ? Math.round(n.loadEventEnd) : 0; })(),
  };
}"""


class ScanSetupError(Exception):
    """Playwright / the browser is missing, or the URL is not usable (exit code 3)."""


@dataclass
class Case:
    group: str        # pages | links | seo | a11y | mobile | site
    check: str
    target: str       # page path, or "site"
    ok: bool = True
    message: str = ""
    details: str = ""
    error: bool = False          # infrastructure problem (environment), not a site bug
    skipped: str = ""            # reason the check could not apply (e.g. page needs a login)
    seconds: float = 0.0
    url: str = ""
    screenshot: str = ""

    def __post_init__(self):
        self.message = self.message or ""     # checks pass `cond and "text"`, so a pass gives False/[]
        self.details = self.details or ""


@dataclass
class Page:
    url: str
    path: str
    status: int = 0
    snap: dict = field(default_factory=dict)
    js_errors: list[str] = field(default_factory=list)
    error: str = ""
    skip: str = ""               # not a page we check (file download, non-HTML, redirects to another site)
    seconds: float = 0.0


def normalise_start(url: str) -> str:
    url = url.strip()
    scheme = re.match(r"^([a-z][a-z0-9+.-]*):(?!\d)", url, re.I)   # "localhost:8080" is a host, not a scheme
    if scheme and scheme.group(1).lower() not in ("http", "https"):
        raise ScanSetupError(f"'{url}' is not a website address - use something like https://example.com")
    if not scheme:
        url = "https://" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ScanSetupError(f"'{url}' is not a website address - use something like https://example.com")
    return clean(url)


def _host(u: str) -> str:
    h = (urlparse(u).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def site_name(url: str) -> str:
    return urlparse(normalise_start(url)).netloc


def canon(u: str, base: str) -> str:
    """Same-site link -> the start address's scheme and host, so http/https and www/no-www are one page."""
    p, b = urlparse(u), urlparse(base)
    if same_site(u, base) and (p.port or None) == (b.port or None):
        p = p._replace(scheme=b.scheme, netloc=b.netloc)
    return clean(p.geturl())


def same_site(u: str, start: str) -> bool:
    return urlparse(u).scheme in ("http", "https") and _host(u) == _host(start)


def clean(u: str) -> str:
    """One key per page. A plain #anchor is dropped (same page), but a hash route like #/contact or #!/shop is
    kept: single-page apps use it as the page address. The path is kept exactly as written: /a and /a/ can be
    different pages on a real server (one may be a 404), so they must not be merged."""
    u, frag = urldefrag(u)
    p = urlparse(u)
    route = frag if frag.startswith(("/", "!/")) else ""
    path = re.sub(r"(?<=/)index\.(html?|php)$", "", p.path or "/", flags=re.I)   # /a/index.html is /a/
    return p._replace(path=path or "/", netloc=p.netloc.lower(), fragment=route).geturl()


def label(u: str) -> str:
    p = urlparse(u)
    return (p.path or "/") + (f"?{p.query}" if p.query else "") + (f"#{p.fragment}" if p.fragment else "")


def _http(session, url: str, timeout: float = 10.0, follow: bool = True):
    """GET without downloading big bodies. Returns (status, content-type, first bytes) or (0, '', error).
    0 means "could not check" (network, TLS inspection, firewall) - never a broken link."""
    try:
        r = session.get(url, timeout=timeout, allow_redirects=follow, stream=True, headers={"User-Agent": UA})
        head = next(r.iter_content(2048), b"") if r.status_code < 400 else b""
        r.close()
        return r.status_code, r.headers.get("content-type", ""), head
    except Exception as e:  # noqa: BLE001 - any network error is a result, not a crash
        return 0, "", f"{type(e).__name__}: {str(e)[:160]}".encode()


def _robots(session, start: str) -> RobotFileParser | None:
    """robots.txt rules. Missing (4xx) = no rules; server error (5xx) = treat everything as disallowed."""
    rp = RobotFileParser()
    try:
        r = session.get(urljoin(start, "/robots.txt"), timeout=10, headers={"User-Agent": UA})
    except Exception:  # noqa: BLE001
        return None
    if r.status_code >= 500:
        rp.parse(["User-agent: *", "Disallow: /"])
        return rp
    if r.status_code != 200:
        return None
    rp.parse(r.text.splitlines())
    return rp


# ---------------------------------------------------------------- checks (pure: easy to unit-test)
def page_cases(pg: Page, budget_s: float) -> list[Case]:
    t, s = pg.path, pg.snap
    if pg.error:
        return [Case("pages", "page_loads", t, ok=False, error=True, message=pg.error, url=pg.url,
                     seconds=pg.seconds)]
    if pg.skip:
        return [Case("pages", "page_loads", t, url=pg.url, seconds=pg.seconds, skipped=pg.skip)]
    if pg.status in (401, 403):   # behind a login: not broken, just out of reach for a read-only scan
        return [Case("pages", "page_loads", t, url=pg.url, seconds=pg.seconds,
                     skipped=f"page needs a sign-in (HTTP {pg.status}) - not scanned")]
    out = []
    # An error screen is short. A long page that merely mentions "404" (an article, "404 Bar & Grill") is not one.
    looks_error = s.get("textLength", 0) < 1500 and bool(
        ERROR_PAGE.search(s.get("title", "")) or any(ERROR_PAGE.search(h) for h in s.get("h1", [])))
    if pg.status >= 400:
        out.append(Case("pages", "page_loads", t, ok=False, message=f"AssertionError: expected the page to load, "
                        f"but the server answered HTTP {pg.status}"))
    elif looks_error:
        out.append(Case("pages", "page_loads", t, ok=False, message="AssertionError: expected real content, but the "
                        "page shows an error/not-found screen",
                        details=f"title: {s.get('title', '')[:120]}\nheadings: {' | '.join(s.get('h1', []))[:200]}"))
    elif s.get("textLength", 0) < 20:
        out.append(Case("pages", "page_loads", t, ok=False, message="AssertionError: expected visible content, but "
                        "the page is blank (no text after loading)"))
    else:
        out.append(Case("pages", "page_loads", t))
    errs = pg.js_errors
    out.append(Case("pages", "no_js_errors", t, ok=not errs, message=errs and
                    f"AssertionError: expected no JavaScript errors, found {len(errs)}: {errs[0][:200]}",
                    details="\n".join(errs[:10])))
    bad = s.get("brokenImages", [])
    out.append(Case("pages", "images_load", t, ok=not bad, message=bad and
                    f"AssertionError: expected all images to load, {len(bad)} broken: {', '.join(bad[:3])}",
                    details="\n".join(bad)))
    ms = s.get("loadMs") or 0
    out.append(Case("pages", "loads_fast", t, ok=not ms or ms <= budget_s * 1000, message=ms > budget_s * 1000 and
                    f"page took {ms / 1000:.1f} s to load, budget {budget_s:g} s (performance)"))
    title = s.get("title", "")
    out.append(Case("seo", "has_title", t, ok=bool(title), message=not title and
                    "AssertionError: expected a page title (browser tab / search result text), found none"))
    h1 = s.get("h1", [])
    out.append(Case("seo", "one_main_heading", t, ok=len(h1) == 1, message=len(h1) != 1 and
                    f"AssertionError: expected exactly 1 main heading (h1), found {len(h1)}"
                    + (f": {' | '.join(h[:50] for h in h1)}" if h1 else "")))
    desc = s.get("description", "").strip()
    out.append(Case("seo", "meta_description", t, ok=bool(desc), message=not desc and
                    "AssertionError: expected a meta description (search result summary), found none"))
    out.append(Case("a11y", "a11y_page_language", t, ok=bool(s.get("lang")), message=not s.get("lang") and
                    "AssertionError: expected <html lang> so screen readers use the right language, found none"))
    for check, items, what in (("a11y_image_alt_text", s.get("noAlt", []), "images without alt text"),
                               ("a11y_link_names", s.get("unnamedLinks", []), "links with no readable name"),
                               ("a11y_form_labels", s.get("unlabelledFields", []), "form fields without a label")):
        out.append(Case("a11y", check, t, ok=not items, message=items and
                        f"AssertionError: expected 0 {what}, found {len(items)}: {', '.join(map(str, items[:3]))}",
                        details="\n".join(map(str, items))))
    nb = s.get("unnamedButtons", 0)
    out.append(Case("a11y", "a11y_button_names", t, ok=not nb, message=nb and
                    f"AssertionError: expected 0 buttons with no readable name, found {nb}"))
    out[0].seconds = pg.seconds          # page_loads carries the page's time
    for c in out:
        c.url = c.url or pg.url
    return out


def site_cases(pages: list[Page], start: str, final_start: str, missing: tuple, sitemap: tuple,
               sitemap_url: str = "") -> list[Case]:
    out = []
    if urlparse(start).scheme == "http" or urlparse(final_start).scheme != "https":
        ok = urlparse(final_start).scheme == "https"
        out.append(Case("site", "uses_https", "site", ok=ok, message=not ok and
                        "AssertionError: expected the site to use HTTPS, it stays on plain http://"))
    m_status, m_url = missing
    if m_status:
        out.append(Case("site", "missing_page_404", "site", ok=m_status in (404, 410), url=m_url,
                        message=m_status not in (404, 410) and
                        f"AssertionError: expected a made-up page to answer 404, it answered {m_status} "
                        "(a 'soft 404': search engines may index error pages and monitoring can't see dead links)"))
    s_status, s_type, s_head = sitemap
    if s_status:
        text = s_head.decode("utf-8", "replace").lstrip().lower() if isinstance(s_head, bytes) else ""
        is_xml = "xml" in s_type or text.startswith("<?xml") or "<urlset" in text or "<sitemapindex" in text
        msg = ("" if s_status == 200 and is_xml else
               "AssertionError: expected /sitemap.xml, but it returns a web page instead of a sitemap"
               if s_status == 200 else f"AssertionError: expected /sitemap.xml, it answered {s_status}")
        if msg and sitemap_url and not sitemap_url.endswith("/sitemap.xml"):
            msg = msg.replace("/sitemap.xml", f"the sitemap named in robots.txt ({label(sitemap_url)})")
        out.append(Case("site", "sitemap", "site", ok=not msg, message=msg,
                        url=sitemap_url or urljoin(start, "/sitemap.xml")))
    # ?page=2 / ?sort= variants of one page rightly share its title, so only plain addresses are compared
    titled = [p for p in pages if not p.error and not p.skip and p.status < 400 and p.snap.get("title")
              and not urlparse(p.url).query]
    if len(titled) > 1:
        seen: dict[str, list[str]] = {}
        for p in titled:
            seen.setdefault(p.snap["title"], []).append(p.path)
        dup = {k: v for k, v in seen.items() if len(v) > 1}
        msg = ""
        if dup:
            title, paths = max(dup.items(), key=lambda kv: len(kv[1]))
            msg = (f"AssertionError: expected every page to have its own title, {sum(map(len, dup.values()))} pages "
                   f"share titles - e.g. '{title[:60]}' on {', '.join(paths[:5])}")
        out.append(Case("seo", "unique_titles", "site", ok=not dup, message=msg,
                        details="\n".join(f"{k}: {', '.join(v)}" for k, v in dup.items())))
    return out


def link_cases(links: dict[str, set[str]], status_of: dict[str, int], cases: list[Case],
               visited: dict[str, str], checked: int) -> list[Case]:
    """One case per broken link target (not one per page that links to it), naming the pages that link to it.

    A broken target that was also scanned as a page already failed its page_loads check: that case gets the
    "linked from" pages added instead of a second, duplicate finding.
    """
    def sources(target):
        own = visited.get(target, label(target))
        src = sorted(s for s in links.get(target, ()) if s != own)
        return f"linked from {len(src)} page(s): {', '.join(src[:5])}" + (" ..." if len(src) > 5 else "") if src else ""

    for c in cases:
        hit = next((t for t, path in visited.items() if path == c.target), None)
        if c.check == "page_loads" and not c.ok and not c.error and hit and sources(hit):
            c.message += f" - {sources(hit).split(':')[0]}"
            c.details = "\n".join(x for x in (c.details, sources(hit)) if x)
    out = []
    for target, st in sorted(status_of.items()):
        if st in (404, 410) or st >= 500:       # 0 = could not check (network/TLS/firewall): not a bug
            why = f"answered HTTP {st}"
            out.append(Case("links", "link_works", label(target), ok=False, url=target,
                            message=f"AssertionError: expected the link to work, it {why} - {sources(target)}",
                            details="\n".join(sorted(links.get(target, ())))))
    if not out:
        unknown = sum(1 for st in status_of.values() if st == 0)
        out.append(Case("links", "link_works", "site", details=f"{checked} link(s) checked over HTTP"
                        + (f", {unknown} could not be checked from this network" if unknown else "")))
    return out


# ---------------------------------------------------------------- JUnit
def _x(text) -> str:
    """XML 1.0 can't hold control characters or lone surrogates; a page could plant them to break the report."""
    return CONTROL.sub("\ufffd", str(text))


def write_junit(cases: list[Case], path: Path, site: str) -> dict:
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite", name=f"qa-ai scan {site}",
                          time=f"{sum(c.seconds for c in cases):.2f}")
    n_fail = n_err = 0
    for c in cases:
        name = f"{c.check}[{c.target}]"
        tc = ET.SubElement(suite, "testcase", classname=f"scan.{c.group}", name=_x(name), file=_x(c.url),
                           time=f"{c.seconds:.2f}")
        if c.skipped:
            ET.SubElement(tc, "skipped", message=_x(c.skipped))
        elif not c.ok:
            el = ET.SubElement(tc, "error" if c.error else "failure",
                               type="ScanError" if c.error else "AssertionError", message=_x(c.message[:800]))
            el.text = _x("\n".join(x for x in (c.message, f"page: {c.url}" if c.url else "", c.details) if x))
            n_err += c.error
            n_fail += not c.error
        if c.screenshot:
            ET.SubElement(tc, "system-out").text = _x(f"screenshot: {c.screenshot}")
    suite.set("tests", str(len(cases)))
    suite.set("failures", str(n_fail))
    suite.set("errors", str(n_err))
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return {"tests": len(cases), "failures": n_fail, "errors": n_err}


def add_scan_defaults(cfg: Config) -> None:
    """Suites and risk areas for scan checks. They go first: every scan check matches one of them, so a word
    in a page address (e.g. "auth" in /basic_auth) can't pull a cosmetic check into a high-risk area."""
    cfg.suites = [*SCAN_SUITES, *cfg.suites]
    cfg.areas = [*SCAN_AREAS, *cfg.areas]


# ---------------------------------------------------------------- crawl
def scan(url: str, out_dir: Path, max_pages: int = 20, phone: bool = True, headed: bool = False,
         delay: float = 0.5, budget_s: float = 8.0, max_links: int = 150) -> Path:
    start = normalise_start(url)          # a bad address is reported before a missing browser add-on
    try:
        from playwright.sync_api import Error as PWError
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ScanSetupError('scan needs the browser add-on: pip install "qa-ai-triage[scan]" '
                             "then: python -m playwright install chromium") from None
    import requests

    max_pages = max(1, max_pages)
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = out_dir / "screenshots"
    shots.mkdir(exist_ok=True)
    session = requests.Session()
    robots = _robots(session, start)
    if robots and robots.crawl_delay(UA):
        delay = max(delay, min(float(robots.crawl_delay(UA)), 10.0))   # honour Crawl-delay (capped at 10 s)
    allowed = lambda u: not robots or robots.can_fetch(UA, u)          # noqa: E731
    print(f"[scan] {start} · up to {max_pages} page(s) · read-only (no forms, no logins, same site only)")

    pages: list[Page] = []
    queue, queued = deque([start]), {start}
    variants: dict[str, int] = {}        # path -> how many ?query variants are queued
    links: dict[str, set[str]] = {}      # same-site link target -> pages that link to it
    skipped_robots = skipped_unsafe = 0
    site = [start]                       # becomes the address the start page really lands on
    cases: list[Case] = []

    def own_error(err) -> bool:
        """Errors thrown by the site's own scripts, not by third-party ads, analytics or chat widgets."""
        urls = re.findall(r"https?://[^\s)'\"]+", getattr(err, "stack", "") or "")
        return not urls or any(same_site(u, site[0]) for u in urls)

    def snapshot(page):
        try:
            return page.evaluate(SNAPSHOT_JS)
        except PWError as e:              # a script or locale redirect replaced the page: read the new one once
            if "context was destroyed" not in str(e) and "navigat" not in str(e).lower():
                raise
            page.wait_for_load_state("load", timeout=15_000)
            return page.evaluate(SNAPSHOT_JS)

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=not headed)
        except PWError as e:
            if "Executable doesn't exist" in str(e) or "playwright install" in str(e):
                raise ScanSetupError("the test browser is not installed - run: python -m playwright install "
                                     "chromium") from None
            raise
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=False)
        while queue and len(pages) < max_pages:
            u = queue.popleft()
            if pages and not allowed(u):
                skipped_robots += 1
                continue
            pg = Page(url=u, path=label(u))
            page = ctx.new_page()
            page.on("pageerror", lambda err, pg=pg: own_error(err) and pg.js_errors.append(str(err)[:300]))
            t0 = time.perf_counter()
            try:
                resp = page.goto(u, wait_until="load", timeout=30_000)
                pg.status = resp.status if resp else 0
                ctype = (resp.headers.get("content-type", "") if resp else "").lower()
                if not pages:
                    site[0] = clean(page.url)
                if not same_site(page.url, site[0]) and not same_site(page.url, start):
                    pg.skip = f"redirects to another site ({urlparse(page.url).hostname}) - not scanned"
                elif ctype and "html" not in ctype:
                    pg.skip = f"not a web page ({ctype.split(';')[0]}) - not scanned"
                else:
                    try:
                        page.wait_for_load_state("networkidle", timeout=5_000)
                    except PWError:
                        pass  # pages that keep polling never go idle; "load" is enough
                    for _ in range(8):  # scroll so lazy images load, then back to the top
                        page.mouse.wheel(0, 900)
                        page.wait_for_timeout(120)
                    page.evaluate("window.scrollTo(0, 0)")
                    page.wait_for_timeout(300)
                    pg.snap = snapshot(page)
                    if BOT_WALL.search(pg.snap.get("title", "")) or (
                            pg.snap.get("textLength", 0) < 600 and BOT_WALL.search(page.content()[:20000])):
                        pg.error = ("Performing security verification (bot-protection page) - the site blocks "
                                    "automated browsers from this network; nothing was bypassed")
            except PWError as e:
                first = str(e).splitlines()[0]
                if "Download is starting" in first:
                    pg.skip = "a file download, not a page - not scanned"
                else:
                    pg.error = f"page could not be opened: {first[:200]}"
            pg.seconds = round(time.perf_counter() - t0, 2)
            pages.append(pg)
            pcs = page_cases(pg, budget_s)
            if any(not c.ok and c.group == "pages" for c in pcs) and not pg.error:
                shot = shots / f"{len(pages):02d}-{re.sub(r'[^A-Za-z0-9]+', '_', pg.path).strip('_')[:60] or 'home'}.png"
                try:
                    page.screenshot(path=str(shot), full_page=False)
                    for c in pcs:
                        if not c.ok:
                            c.screenshot = str(shot.resolve())
                except PWError:
                    pass
            cases += pcs
            page.close()
            status = ("blocked" if "bot-protection" in pg.error else "error" if pg.error else
                      "skipped" if pg.skip else pg.status)
            print(f"[scan] {len(pages):>3}/{max_pages} {pg.path[:70]}  ({status}, {pg.seconds:.1f}s)")
            if "bot-protection" in pg.error:
                break
            for href in pg.snap.get("links", []):
                if not (same_site(href, start) or same_site(href, site[0])):
                    continue
                c = canon(href, site[0])
                if UNSAFE.search(label(c)):
                    skipped_unsafe += c not in queued
                    queued.add(c)
                    continue
                links.setdefault(c, set()).add(pg.path)
                if c in queued or DOWNLOAD_EXT.search(urlparse(c).path):
                    continue
                key = urlparse(c).path
                if urlparse(c).query:                 # ?page=2, ?sort=... : a few variants per page at most
                    variants[key] = variants.get(key, 0) + 1
                    if variants[key] > 3:
                        continue
                queued.add(c)
                queue.append(c)
            if queue and len(pages) < max_pages:
                time.sleep(delay)

        if phone and pages:
            mctx = browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True,
                                       device_scale_factor=2, accept_downloads=False)
            for pg in [p for p in pages if not p.error and not p.skip and p.status < 400][:10]:
                page = mctx.new_page()
                try:
                    page.goto(pg.url, wait_until="load", timeout=30_000)
                    page.wait_for_timeout(800)
                    # can the visitor really scroll sideways? (overflow clipped by CSS doesn't count)
                    over = page.evaluate("() => { window.scrollTo(9999, 0); const x = Math.round(window.scrollX);"
                                         " window.scrollTo(0, 0); return x; }")
                    case = Case("mobile", "fits_phone_screen", pg.path, ok=over <= 5, url=pg.url, message=over > 5 and
                                f"AssertionError: expected the page to fit a 375px phone screen, it scrolls {over}px "
                                "sideways")
                    if not case.ok:
                        name = re.sub(r'[^A-Za-z0-9]+', '_', pg.path).strip('_')[:60] or 'home'
                        shot = shots / f"phone-{name}.png"
                        page.screenshot(path=str(shot))
                        case.screenshot = str(shot.resolve())
                except PWError as e:
                    case = Case("mobile", "fits_phone_screen", pg.path, ok=False, error=True, url=pg.url,
                                message=f"phone view could not be opened: {str(e).splitlines()[0][:200]}")
                finally:
                    page.close()
                cases.append(case)
                time.sleep(delay / 2)
        browser.close()

    # links: scanned pages already have a result; check the most-linked others over HTTP (politely, capped)
    visited = {clean(p.url) for p in pages}
    blocked = any("bot-protection" in p.error for p in pages)
    status_of: dict[str, int] = {}
    todo = [t for t in sorted(links, key=lambda t: (-len(links[t]), t))
            if t not in visited and not urlparse(t).fragment and allowed(t)]  # hash routes can't be checked over HTTP
    if blocked:
        todo = []
    for target in todo[:max_links]:
        status_of[target] = _http(session, target, follow=False)[0]   # a redirect counts as working
        time.sleep(max(delay / 2, 0.2))
    checked, unchecked = len(status_of), max(len(todo) - max_links, 0)
    cases += link_cases(links, status_of, cases, {clean(p.url): p.path for p in pages}, checked)

    if not blocked and pages and not pages[0].error:
        final = site[0]
        miss_url = urljoin(final, f"/qa-ai-check-missing-{secrets.token_hex(4)}")
        missing = (_http(session, miss_url)[0], miss_url)
        listed = [m for m in (robots.site_maps() or []) if same_site(m, final)] if robots else []
        sitemap_url = listed[0] if listed else urljoin(final, "/sitemap.xml")
        cases += site_cases(pages, start, final, missing, _http(session, sitemap_url), sitemap_url)

    junit = out_dir / "scan-junit.xml"
    summary = write_junit(cases, junit, _host(start))
    notes = [f"{n} {what}" for n, what in ((skipped_robots, "skipped (robots.txt)"),
                                           (skipped_unsafe, "link(s) not opened because they could change something "
                                                            "(log out, delete, add to cart...)"),
                                           (unchecked, "link(s) not checked (limit reached)")) if n]
    more = f" · {len(queue)} more page(s) found - raise --max-pages to scan them" if queue else ""
    print(f"[scan] {len(pages)} page(s) scanned, {checked} extra link(s) checked · {summary['tests']} checks, "
          f"{summary['failures']} failed, {summary['errors']} could not run{more}")
    for n in notes:
        print(f"[scan] note: {n}")
    return junit
