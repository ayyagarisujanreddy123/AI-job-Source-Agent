from __future__ import annotations

"""
stage2_careers.py — Stage 2: Career Page Finder.

For each company, discover the careers / jobs page URL using a 3-tier strategy:
  1. Guess common URL paths and check HTTP status codes.
  2. Scrape the homepage and look for career-related <a> links.
  3. Fallback: SerpAPI Google search  →  site:domain.com careers

Returns the company dict enriched with ``career_page_url``
(or ``"NOT_FOUND"`` on failure).
"""

import os
import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from utils import clean_url, get_user_agent, log_error, logger, retry

load_dotenv()

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

# ── detection keywords ──────────────────────────────────────────────────────

COMMON_PATHS = [
    "/careers", "/jobs", "/work-with-us", "/join-us", "/join",
    "/about/careers", "/company/careers", "/opportunities", "/hiring",
    "/en/careers", "/careers/", "/jobs/", "/open-roles",
]

LINK_TEXT_KEYWORDS = [
    "career", "job", "hiring", "join", "work with us", "opportunities",
    "we're hiring", "open roles", "come work", "join the team",
    "work at", "open positions",
]


# ── tier 1: guess common paths ─────────────────────────────────────────────

async def _try_common_paths(base_url: str) -> str | None:
    """Probe well-known career page paths. Return the first that responds
    with HTTP 200 (following redirects)."""
    headers = {"User-Agent": get_user_agent()}

    async with httpx.AsyncClient(
        timeout=10, follow_redirects=True, headers=headers
    ) as client:
        for path in COMMON_PATHS:
            url = urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))
            try:
                resp = await client.head(url, follow_redirects=True)
                if resp.status_code == 200:
                    # Quick sanity check: make sure we didn't just redirect
                    # to the homepage
                    if urlparse(str(resp.url)).path not in ("/", ""):
                        logger.info("  ✓ Found via common path: %s", resp.url)
                        return clean_url(str(resp.url))
                    # Also accept if the original path is in the final URL
                    if path.strip("/") in str(resp.url):
                        logger.info("  ✓ Found via common path: %s", resp.url)
                        return clean_url(str(resp.url))
            except Exception:
                continue  # network error, try next path

    return None


# ── tier 2: scrape homepage links ───────────────────────────────────────────

async def _scrape_homepage_links(base_url: str) -> str | None:
    """Load the homepage HTML and look for <a> tags whose href or
    visible text match career-related keywords."""
    headers = {"User-Agent": get_user_agent()}

    try:
        async with httpx.AsyncClient(
            timeout=15, follow_redirects=True, headers=headers
        ) as client:
            resp = await client.get(base_url)
            if resp.status_code != 200:
                return None
            html = resp.text
    except Exception:
        return None

    soup = BeautifulSoup(html, "html.parser")

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].lower()
        text = a_tag.get_text(strip=True).lower()

        # Check href path segments
        for kw in LINK_TEXT_KEYWORDS:
            if kw in href or kw in text:
                full_url = urljoin(base_url, a_tag["href"])
                logger.info("  ✓ Found via homepage link: %s", full_url)
                return clean_url(full_url)

    return None


# ── tier 3: SerpAPI Google search ───────────────────────────────────────────

async def _search_serpapi(domain: str) -> str | None:
    """Google search  site:<domain> careers  via SerpAPI."""
    if not SERPAPI_KEY or SERPAPI_KEY.startswith("your_"):
        logger.debug("  No SERPAPI_KEY — skipping Google fallback.")
        return None

    params = {
        "q": f"site:{domain} careers",
        "api_key": SERPAPI_KEY,
        "engine": "google",
        "num": 5,
    }

    async def _call():
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get("https://serpapi.com/search", params=params)
            resp.raise_for_status()
            return resp.json()

    try:
        data = await retry(_call, retries=3, backoff=2)
    except Exception as exc:
        logger.warning("  SerpAPI error: %s", exc)
        return None

    for result in data.get("organic_results", []):
        link = result.get("link", "")
        if domain in link:
            logger.info("  ✓ Found via SerpAPI: %s", link)
            return clean_url(link)

    return None


# ── PUBLIC API ──────────────────────────────────────────────────────────────

async def find_career_page(company: dict) -> dict:
    """
    Stage 2 entry-point.

    Parameters
    ----------
    company : dict
        Must contain ``company_name`` and ``company_website_url``.

    Returns
    -------
    dict with keys: company_name, company_website_url, career_page_url.
    ``career_page_url`` is ``"NOT_FOUND"`` when all tiers fail.
    """
    name = company["company_name"]
    base_url = company["company_website_url"]
    logger.info("Stage 2 → %s (%s)", name, base_url)

    career_url: str | None = None

    try:
        # Tier 1 — common paths
        career_url = await _try_common_paths(base_url)

        # Tier 2 — homepage link scraping
        if not career_url:
            career_url = await _scrape_homepage_links(base_url)

        # Tier 3 — SerpAPI
        if not career_url:
            domain = urlparse(base_url).netloc
            career_url = await _search_serpapi(domain)

    except Exception as exc:
        log_error(name, 2, str(exc))
        logger.error("  Stage 2 failed for %s: %s", name, exc)

    result = {
        "company_name": name,
        "company_website_url": base_url,
        "career_page_url": career_url or "NOT_FOUND",
    }

    if career_url:
        logger.info("  ✅ Career page: %s", career_url)
    else:
        logger.warning("  ❌ Career page NOT_FOUND for %s", name)

    return result
