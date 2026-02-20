from __future__ import annotations

"""
stage1_linkedin.py — Stage 1: LinkedIn Company Extraction.

Primary  : Crawlbase Crawling API (requires CRAWLBASE_JS_TOKEN).
           Uses the JavaScript token to render LinkedIn's dynamic content,
           then parses the HTML for company names and profile links.

Fallback : Playwright stealth scrape of LinkedIn's public job search page
           (no login required — works on the guest-visible listing).

Returns a list of dicts: [{"company_name": str, "company_website_url": str}, ...]
"""

import os
import re
from urllib.parse import urljoin, urlparse, urlencode, quote

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from utils import clean_url, get_user_agent, log_error, logger, retry

load_dotenv()

CRAWLBASE_TOKEN = os.getenv("CRAWLBASE_TOKEN", "")
MAX_COMPANIES = int(os.getenv("MAX_COMPANIES", "20"))


# ── helpers ──────────────────────────────────────────────────────────────────

def _extract_company_website_from_name(company_name: str) -> str:
    """Heuristic: lowercase the company name, strip non-alphanumeric chars,
    and guess a .com domain."""
    slug = re.sub(r"[^a-z0-9]", "", company_name.lower())
    return f"https://www.{slug}.com"


def _parse_linkedin_html(html: str) -> list[dict]:
    """Parse LinkedIn job search HTML and extract company names + links."""
    soup = BeautifulSoup(html, "html.parser")
    companies: list[dict] = []
    seen: set[str] = set()

    # LinkedIn guest job cards typically sit inside <div class="base-card"> or
    # <div class="base-search-card">.
    cards = soup.select(
        "div.base-card, div.base-search-card, li.jobs-search-results__list-item"
    )

    for card in cards:
        if len(companies) >= MAX_COMPANIES:
            break

        # --- company name ---
        name_el = (
            card.select_one("h4.base-search-card__subtitle a")
            or card.select_one("a.hidden-nested-link")
            or card.select_one("h4")
        )
        company_name = name_el.get_text(strip=True) if name_el else ""
        if not company_name or company_name in seen:
            continue
        seen.add(company_name)

        # --- company LinkedIn profile link ---
        company_link = ""
        if name_el and name_el.name == "a":
            company_link = name_el.get("href", "")
        else:
            link_el = card.select_one("a[href*='/company/']")
            if link_el:
                company_link = link_el.get("href", "")

        # Use heuristic to guess the company website
        website = _extract_company_website_from_name(company_name)

        companies.append({
            "company_name": company_name,
            "company_website_url": clean_url(website),
            "_linkedin_url": clean_url(company_link) if company_link else "",
        })

    # Fallback: try alternative selectors for newer LinkedIn layouts
    if not cards:
        all_links = soup.find_all("a", href=True)
        for a_tag in all_links:
            href = a_tag.get("href", "")
            if "/company/" in href and "linkedin.com" in href:
                name = a_tag.get_text(strip=True)
                if name and name not in seen and len(name) > 1:
                    seen.add(name)
                    website = _extract_company_website_from_name(name)
                    companies.append({
                        "company_name": name,
                        "company_website_url": clean_url(website),
                        "_linkedin_url": clean_url(href),
                    })
                    if len(companies) >= MAX_COMPANIES:
                        break

    return companies


# ── PRIMARY: Crawlbase approach ─────────────────────────────────────────────

async def _get_companies_crawlbase(linkedin_url: str) -> list[dict]:
    """
    Use Crawlbase Crawling API to fetch the LinkedIn job search page.
    The JS token is required for LinkedIn because it renders content
    via JavaScript.

    API docs: https://crawlbase.com/docs/crawling-api/
    Endpoint: GET https://api.crawlbase.com/?token=<TOKEN>&url=<ENCODED_URL>
    """
    if not CRAWLBASE_TOKEN:
        logger.info("No CRAWLBASE_TOKEN — skipping Crawlbase approach.")
        return []

    logger.info("Stage 1 [Crawlbase]: Fetching LinkedIn page…")

    async def _call():
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(
                "https://api.crawlbase.com/",
                params={
                    "token": CRAWLBASE_TOKEN,
                    "url": linkedin_url,
                    "ajax_wait": "true",        # Wait for JS to render
                    "page_wait": "5000",        # Wait 5s for dynamic content
                    "scroll": "true",           # Scroll the page to load more
                    "scroll_interval": "1000",  # Scroll every 1s
                },
            )
            resp.raise_for_status()
            return resp.text

    try:
        html = await retry(_call, retries=3, backoff=3)
    except Exception as exc:
        logger.warning("Crawlbase API failed: %s", exc)
        log_error("ALL", 1, f"Crawlbase API error: {exc}")
        return []

    # Validate response — Crawlbase may return plain-text messages
    # (e.g. domain agreement required) instead of actual HTML.
    if not html or len(html) < 200 or "<html" not in html.lower():
        logger.warning(
            "Stage 1 [Crawlbase]: Response is not valid HTML. "
            "Response: %s", html[:300] if html else "(empty)"
        )
        return []

    companies = _parse_linkedin_html(html)
    if companies:
        logger.info("Stage 1 [Crawlbase]: Extracted %d companies.", len(companies))
    else:
        logger.warning("Stage 1 [Crawlbase]: No companies parsed from response.")

    return companies


# ── FALLBACK: Playwright stealth scrape ─────────────────────────────────────

async def _get_companies_playwright(linkedin_url: str) -> list[dict]:
    """
    Scrape LinkedIn's *guest-visible* job search results page using
    Playwright in headless Chromium.  No login is needed — LinkedIn shows
    a limited public listing to unauthenticated visitors.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright is not installed. Run: pip install playwright && playwright install chromium")
        return []

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=get_user_agent(),
                viewport={"width": 1280, "height": 800},
                java_script_enabled=True,
            )
            page = await context.new_page()

            logger.info("Stage 1 [Playwright]: Loading LinkedIn search page…")
            await page.goto(linkedin_url, wait_until="domcontentloaded", timeout=30_000)

            # Scroll a few times to trigger lazy-loaded cards
            for _ in range(5):
                await page.evaluate("window.scrollBy(0, 800)")
                await page.wait_for_timeout(1000)

            html = await page.content()
            await browser.close()

        companies = _parse_linkedin_html(html)

    except Exception as exc:
        logger.error("Stage 1 [Playwright] error: %s", exc)
        log_error("ALL", 1, f"Playwright scrape error: {exc}")
        return []

    return companies


# ── PUBLIC API ──────────────────────────────────────────────────────────────

async def get_companies(linkedin_url: str) -> list[dict]:
    """
    Stage 1 entry-point.
    Returns up to MAX_COMPANIES dicts with *company_name* and
    *company_website_url*.  Tries Crawlbase first, then Playwright.
    """
    logger.info("═══ Stage 1: Extracting companies from LinkedIn ═══")

    # Try Crawlbase first
    companies = await _get_companies_crawlbase(linkedin_url)

    if not companies:
        logger.info("Crawlbase returned no results — falling back to Playwright.")
        companies = await _get_companies_playwright(linkedin_url)

    # Remove internal helper keys before returning
    for c in companies:
        c.pop("_linkedin_url", None)

    logger.info("Stage 1 complete → %d companies found.", len(companies))
    return companies[:MAX_COMPANIES]
