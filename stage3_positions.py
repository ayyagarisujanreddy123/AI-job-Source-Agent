from __future__ import annotations

"""
stage3_positions.py — Stage 3: Open Job Position Extractor.

Given a company dict with a ``career_page_url``, load the page in Playwright,
wait for JS rendering, scroll to trigger lazy-loaded content, then scan <a>
tags for patterns that look like individual job listings.

Returns the company dict enriched with ``open_position_url``
(or ``"NO_OPENINGS_FOUND"`` when nothing matches).
"""

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from utils import clean_url, get_user_agent, log_error, logger

# ── detection patterns ──────────────────────────────────────────────────────

HREF_PATTERNS = [
    "/job/", "/jobs/", "/position/", "/opening/", "/role/",
    "/apply/", "/requisition/", "/listing/", "/vacancy/",
    "/postings/", "/opportunities/",
]

EXTERNAL_JOB_BOARDS = [
    "greenhouse.io", "lever.co", "workday.com",
    "bamboohr.com", "ashbyhq.com", "smartrecruiters.com",
    "myworkdayjobs.com", "icims.com", "jobvite.com",
    "boards.greenhouse.io", "jobs.lever.co",
]

JOB_TITLE_KEYWORDS = [
    "engineer", "manager", "developer", "designer", "analyst",
    "director", "specialist", "coordinator", "associate",
    "scientist", "architect", "lead", "head of", "vp of",
    "intern", "recruiter", "consultant", "strategist",
    "administrator", "technician", "product",
]


# ── helpers ─────────────────────────────────────────────────────────────────

def _is_job_link(href: str, text: str) -> bool:
    """Return True if the href or visible text suggest a single job listing."""
    href_lower = href.lower()
    text_lower = text.lower()

    # Check href path patterns
    for pattern in HREF_PATTERNS:
        if pattern in href_lower:
            return True

    # Check external job boards
    for board in EXTERNAL_JOB_BOARDS:
        if board in href_lower:
            return True

    # Check visible text for job title keywords
    for kw in JOB_TITLE_KEYWORDS:
        if kw in text_lower:
            return True

    return False


def _is_aggregation_link(href: str, text: str) -> bool:
    """Return True if the link is likely a category/list page rather than a
    single job.  We want to skip these."""
    skip_texts = [
        "view all", "see all", "all jobs", "all openings",
        "all positions", "browse", "search jobs", "filter",
        "departments", "locations", "teams",
    ]
    text_lower = text.lower().strip()
    for s in skip_texts:
        if text_lower == s or text_lower.startswith(s):
            return True
    return False


# ── PUBLIC API ──────────────────────────────────────────────────────────────

async def find_open_position(company: dict) -> dict:
    """
    Stage 3 entry-point.

    Parameters
    ----------
    company : dict
        Must contain ``company_name`` and ``career_page_url``.
        If ``career_page_url`` is ``"NOT_FOUND"``, immediately returns
        ``"NOT_FOUND"`` for the position as well.

    Returns
    -------
    dict with keys: company_name, career_page_url, open_position_url.
    """
    name = company["company_name"]
    career_url = company["career_page_url"]

    # Skip if Stage 2 was unsuccessful
    if career_url == "NOT_FOUND":
        logger.info("Stage 3 → %s — skipped (career page NOT_FOUND)", name)
        return {
            "company_name": name,
            "career_page_url": "NOT_FOUND",
            "open_position_url": "NOT_FOUND",
        }

    logger.info("Stage 3 → %s (%s)", name, career_url)

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright not installed.")
        log_error(name, 3, "Playwright not installed")
        return {
            "company_name": name,
            "career_page_url": career_url,
            "open_position_url": "NO_OPENINGS_FOUND",
        }

    open_url: str | None = None

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=get_user_agent(),
                viewport={"width": 1280, "height": 900},
            )
            page = await context.new_page()

            # Navigate to the career page
            await page.goto(career_url, wait_until="domcontentloaded", timeout=30_000)

            # Wait for dynamic content to render
            await page.wait_for_timeout(2000)

            # Scroll down to trigger lazy-loading
            for _ in range(4):
                await page.evaluate("window.scrollBy(0, 600)")
                await page.wait_for_timeout(800)

            # Grab final HTML
            html = await page.content()
            await browser.close()

        soup = BeautifulSoup(html, "html.parser")

        # Scan all <a> tags for job listing patterns
        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            text = a_tag.get_text(strip=True)

            # Skip empty or javascript: links
            if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
                continue

            # Skip broad aggregation links
            if _is_aggregation_link(href, text):
                continue

            if _is_job_link(href, text):
                # Resolve to absolute URL
                full_url = urljoin(career_url, href)
                open_url = clean_url(full_url)
                break  # take the first good match

    except Exception as exc:
        log_error(name, 3, str(exc))
        logger.error("  Stage 3 error for %s: %s", name, exc)

    result = {
        "company_name": name,
        "career_page_url": career_url,
        "open_position_url": open_url or "NO_OPENINGS_FOUND",
    }

    if open_url:
        logger.info("  ✅ Open position: %s", open_url)
    else:
        logger.warning("  ⚠️  NO_OPENINGS_FOUND for %s", name)

    return result
