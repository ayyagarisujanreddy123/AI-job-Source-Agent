"""
main.py — Pipeline Orchestrator for the AI Job Source Agent.

Runs the 3-stage pipeline:
  Stage 1 → Extract companies from LinkedIn
  Stage 2 → Discover career pages (parallel, Semaphore-limited)
  Stage 3 → Extract open position URLs (parallel, Semaphore-limited)

Outputs results to job_sources_output.csv and prints a terminal summary.
"""

import asyncio
import os
import sys

import pandas as pd
from dotenv import load_dotenv

from stage1_linkedin import get_companies
from stage2_careers import find_career_page
from stage3_positions import find_open_position
from utils import logger

load_dotenv()

# Maximum concurrent browser / HTTP workers
SEMAPHORE = asyncio.Semaphore(5)

LINKEDIN_URL = os.getenv(
    "LINKEDIN_JOB_SEARCH_URL",
    "https://www.linkedin.com/jobs/search/?keywords=engineer",
)
OUTPUT_CSV = "job_sources_output.csv"


# ── semaphore wrappers ──────────────────────────────────────────────────────

async def _stage2_worker(company: dict) -> dict:
    """Run Stage 2 for one company, respecting the concurrency semaphore."""
    async with SEMAPHORE:
        return await find_career_page(company)


async def _stage3_worker(company: dict) -> dict:
    """Run Stage 3 for one company, respecting the concurrency semaphore."""
    async with SEMAPHORE:
        return await find_open_position(company)


# ── main pipeline ───────────────────────────────────────────────────────────

async def main():
    """Run the full 3-stage pipeline."""

    print()
    print("╔══════════════════════════════════════════════════╗")
    print("║         AI  JOB  SOURCE  AGENT  🚀               ║")
    print("╚══════════════════════════════════════════════════╝")
    print()

    # ── Stage 1 ─────────────────────────────────────────────
    logger.info("Starting pipeline with LinkedIn URL:\n  %s\n", LINKEDIN_URL)
    companies = await get_companies(LINKEDIN_URL)

    if not companies:
        logger.error("Stage 1 returned 0 companies. Exiting.")
        print("\n❌ No companies were extracted. Check agent_errors.log for details.")
        return

    logger.info("─" * 55)

    # ── Stage 2 — find career pages (parallel) ──────────────
    logger.info("═══ Stage 2: Finding career pages (parallel) ═══")
    stage2_tasks = [_stage2_worker(c) for c in companies]
    stage2_results = await asyncio.gather(*stage2_tasks, return_exceptions=True)

    # Normalise: if a task raised, build a NOT_FOUND entry
    enriched: list[dict] = []
    for comp, result in zip(companies, stage2_results):
        if isinstance(result, Exception):
            logger.error("Stage 2 exception for %s: %s", comp["company_name"], result)
            enriched.append({
                "company_name": comp["company_name"],
                "company_website_url": comp["company_website_url"],
                "career_page_url": "NOT_FOUND",
            })
        else:
            enriched.append(result)

    logger.info("─" * 55)

    # ── Stage 3 — extract open positions (parallel) ─────────
    logger.info("═══ Stage 3: Extracting open positions (parallel) ═══")
    stage3_tasks = [_stage3_worker(c) for c in enriched]
    stage3_results = await asyncio.gather(*stage3_tasks, return_exceptions=True)

    final: list[dict] = []
    for comp, result in zip(enriched, stage3_results):
        if isinstance(result, Exception):
            logger.error("Stage 3 exception for %s: %s", comp["company_name"], result)
            final.append({
                "company_name": comp["company_name"],
                "career_page_url": comp.get("career_page_url", "NOT_FOUND"),
                "open_position_url": "NO_OPENINGS_FOUND",
            })
        else:
            final.append(result)

    logger.info("─" * 55)

    # ── Write CSV ───────────────────────────────────────────
    df = pd.DataFrame(final, columns=[
        "company_name", "career_page_url", "open_position_url",
    ])
    df.to_csv(OUTPUT_CSV, index=False)
    logger.info("Results saved to %s", OUTPUT_CSV)

    # ── Terminal summary ────────────────────────────────────
    total = len(final)
    careers_found = sum(1 for r in final if r["career_page_url"] != "NOT_FOUND")
    positions_found = sum(1 for r in final if r["open_position_url"] not in ("NOT_FOUND", "NO_OPENINGS_FOUND"))
    failed = total - careers_found

    print()
    print("═" * 50)
    print("   📋  PIPELINE SUMMARY")
    print("═" * 50)
    print(f"  ✅ Total companies processed : {total}")
    print(f"  ✅ Career pages found        : {careers_found}")
    print(f"  ✅ Open positions found       : {positions_found}")
    print(f"  ❌ Failed                     : {failed}")
    print("═" * 50)
    print(f"\n  📄 Output file: {OUTPUT_CSV}")
    print(f"  📝 Error log  : agent_errors.log\n")


# ── entry-point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    asyncio.run(main())
