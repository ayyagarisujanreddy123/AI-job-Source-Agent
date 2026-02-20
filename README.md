# AI Job Source Agent 🚀

A fully automated, asynchronous 3-stage Python pipeline that crawls LinkedIn job listings, discovers company career pages, and extracts real open job position URLs — outputting everything into a structured CSV file.

## 🏗 Architecture & Data Flow

The agent runs an end-to-end pipeline orchestrated by `main.py` using `asyncio` for high concurrency (capped at 5 parallel workers).

### Stage 1: LinkedIn Company Extraction (`stage1_linkedin.py`)
**Goal:** Extract up to `MAX_COMPANIES` company names and website URLs from a LinkedIn job search URL.
1. **Primary Method:** Uses the **Crawlbase Crawling API** (with JS token) to render LinkedIn's dynamic content and parse company data.
2. **Fallback Method:** If Crawlbase fails or returns an error, it falls back to a **Playwright stealth scraper** that visits LinkedIn's guest-visible public job boards.

### Stage 2: Career Page Discovery (`stage2_careers.py`)
**Goal:** Find the careers/jobs page for each company extracted in Stage 1.
1. **Tier 1:** Probes common URL paths (e.g., `/careers`, `/jobs`, `/join-us`) and checks for HTTP 200 responses.
2. **Tier 2:** Scrapes the company homepage for `<a>` tags containing career-related keywords.
3. **Tier 3 (Fallback):** Performs a Google search via **SerpAPI** (`site:domain.com careers`).

### Stage 3: Job Position Extractor (`stage3_positions.py`)
**Goal:** Find an actual open job position link on the company's career page.
- Uses **Playwright** (headless Chromium) to load the page, wait for JavaScript execution, and scroll down to trigger lazy-loaded job boards.
- Scans the DOM for specific `href` URL patterns (e.g., `/job/`, `/apply/`) and known external job boards (e.g., Greenhouse, Lever, Workday).

---

## 🔑 Required API Keys

You need two API keys to run the primary pipeline at full capacity:

1. **Crawlbase JS Token:** 
   - Used for rendering LinkedIn in Stage 1.
   - Get it at: [Crawlbase Dashboard](https://crawlbase.com) -> Dashboard -> Your tokens.
   - **Crucial Step:** You MUST enable the LinkedIn domain agreement in your Crawlbase account: [LinkedIn Agreement](https://crawlbase.com/dashboard/account/domain/linkedin/agreement). Without this, Crawlbase will return an error message instead of HTML.

2. **SerpAPI Key:**
   - Used as a fallback in Stage 2 to Google search for career pages.
   - Get it at: [SerpAPI Dashboard](https://serpapi.com).

*(Note: If API keys are missing, the pipeline gracefully falls back to Playwright and heuristic scraping, though accuracy will be lower).*

---

## 💻 Installation & Setup

**1. Clone or navigate to the project directory**
```bash
cd /Users/sujanreddyayyagari/Desktop/AI_job_source_Agent
```

**2. Set up Environment Variables**
Copy the example config file and add your actual API keys:
```bash
cp .env.example .env
```
Edit the `.env` file to include your `CRAWLBASE_TOKEN` and `SERPAPI_KEY`. (You can also adjust `LINKEDIN_JOB_SEARCH_URL` and `MAX_COMPANIES` here).

**3. Install Python Dependencies**
```bash
pip install -r requirements.txt
```

**4. Install Playwright Browsers**
The agent requires headless Chromium to process JavaScript-heavy pages:
```bash
playwright install chromium
```

---

## 🚀 Usage

Run the orchestrator:
```bash
python main.py
```

### What to Expect:
- The terminal will display live progress logs for all 3 stages.
- Failed network requests automatically retry using **exponential backoff**.
- A final summary will print out in the terminal showing the success/fail rates.

---

## 📄 Output

### 1. `job_sources_output.csv`
The final results are saved in a clean CSV file with the following format:
```csv
company_name,career_page_url,open_position_url
Nike,https://careers.nike.com,https://careers.nike.com/career-areas
Etsy,https://careers.etsy.com,https://careers.etsy.com/engineering
Zobility,https://www.zobility.com/careers,NO_OPENINGS_FOUND
Rolls-Royce,NOT_FOUND,NOT_FOUND
```

### 2. `agent_errors.log`
Any underlying errors, Playwright timeouts, or HTTP failures are cleanly appended to this log file with timestamps, stage indicators, and company names for easy debugging.
