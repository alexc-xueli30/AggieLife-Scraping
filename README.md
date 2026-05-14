# AggieLife-Scraping

A two-stage pipeline that scrapes the [UC Davis AggieLife](https://aggielife.ucdavis.edu) club directory to collect contact details, social media links, and leadership information for student organizations.

## Overview

- **Stage 1** (`aggie_scraper.py`) navigates the AggieLife all-clubs page with a headless browser, clicks "Load all", scrolls to force lazy-loading, and extracts every club's name, contact info, and website link into a CSV.
- **Stage 2** (`club_enricher.py`) reads a manually filtered subset of clubs, visits each club's AggieLife profile and any linked external website (Linktree, Carrd, Wix, Google Sites, etc.), and extracts emails, social media profiles, and board/leadership lines into both a long-form and a summary CSV.

## Prerequisites

- Python 3.8+
- [Playwright](https://playwright.dev/python/) (async API)
- [pandas](https://pandas.pydata.org/)

## Installation

```bash
# 1. Install Python dependencies
pip install playwright pandas

# 2. Install the Playwright browser binaries (Chromium is required)
playwright install
```

## Usage

### Stage 1: Scrape the club directory

Run `aggie_scraper.py` to build the initial club listing:

```bash
python aggie_scraper.py
```

This launches a Chromium browser window (non-headless), loads the AggieLife directory at:

```
https://aggielife.ucdavis.edu/club_signup?view=all&group_type=47470&category_tags=
```

It clicks the "Load all" button and scrolls the page to ensure every club card is rendered, then extracts club data via an in-page JavaScript snippet.

**Output:** `clubs_clean.csv`

| Column    | Description                        |
|-----------|------------------------------------|
| `name`    | Club name                          |
| `contact` | Contact string parsed from the card |
| `website` | URL linked from the "Website" button |

### Stage 2: Enrich club contacts

Stage 2 requires a filtered input CSV that you prepare manually from the Stage 1 output.

#### Prepare the input CSV

1. Open `clubs_clean.csv` from Stage 1.
2. Filter it down to the clubs you want to enrich.
3. Save the filtered file as **`AggieLife Scraping - Filtered Relevant Clubs.csv`** in the repository root.

The CSV must contain at least two columns:
- A **name** column (recognized headers: `Club Name`, `club_name`, `name`, `Club name`)
- A **website** column (recognized headers: `website`, `Website`, `url`, `URL`)

#### Run the enricher

```bash
python club_enricher.py
```

This launches a headless Chromium browser and, for each club in the input CSV:

1. Visits the club's AggieLife profile page.
2. Extracts emails, social links, leadership/board lines, and relevant page links.
3. If an external (non-AggieLife) website is found, follows it and crawls up to 8 internal pages (`MAX_INTERNAL_PAGES`), prioritizing pages whose anchor text or URL contains keywords like "about", "team", "contact", "leadership", "board", "join", etc.

Site types are classified automatically: `aggielife`, `linktree`, `carrd`, `weebly`, `google_site`, `wix`, or `external`.

**Output files:**

#### `club_contacts_long.csv`

One row per extracted data point (long/tidy format).

| Column       | Description                                                                 |
|--------------|-----------------------------------------------------------------------------|
| `club_name`  | Club name                                                                   |
| `website`    | Original website URL from the input CSV                                     |
| `site_type`  | Classified site type (`aggielife`, `linktree`, `wix`, `external`, etc.)     |
| `source_url` | The specific page the data was scraped from                                 |
| `field_type` | Category of the extracted item (`email`, `social`, `person_or_role`, `relevant_link`, `external_website`, `error`, `note`) |
| `label`      | Subcategory or platform name (e.g., `instagram`, `mailto_email`, `board_or_leadership_line`) |
| `value`      | The extracted value (email address, URL, leadership line text, etc.)        |

#### `club_contacts_summary.csv`

One row per club with aggregated/best-of fields.

| Column              | Description                                          |
|---------------------|------------------------------------------------------|
| `club_name`         | Club name                                            |
| `original_website`  | Website URL from the input CSV                       |
| `site_types_found`  | Pipe-separated list of site types encountered        |
| `external_website`  | Best external (non-AggieLife) website found           |
| `general_email`     | Primary email address found                          |
| `other_emails`      | Pipe-separated additional email addresses             |
| `instagram`         | Instagram profile URL                                |
| `linkedin`          | LinkedIn profile URL                                 |
| `linktree`          | Linktree URL                                         |
| `facebook`          | Facebook page URL                                    |
| `discord`           | Discord invite URL                                   |
| `youtube`           | YouTube channel URL                                  |
| `tiktok`            | TikTok profile URL                                   |
| `x_twitter`         | X / Twitter profile URL                              |
| `contact_page`      | URL of a contact-related page                        |
| `about_page`        | URL of an about page                                 |
| `team_page`         | URL of a team/leadership/staff page                  |
| `join_page`         | URL of a join/apply page                             |
| `board_page`        | URL of a board/officer/exec page                     |
| `leadership_lines`  | Pipe-separated leadership/board lines extracted from page text |

## Configuration

Key constants in `club_enricher.py` that you may want to adjust:

| Constant             | Default | Description                                              |
|----------------------|---------|----------------------------------------------------------|
| `PAGE_TIMEOUT`       | 20000   | Page load timeout in milliseconds                        |
| `MAX_INTERNAL_PAGES` | 8       | Maximum number of internal pages to crawl per external site |

## Known Limitations

- **No rate limiting.** There are no delays between requests in `club_enricher.py` beyond the page load timeout and a fixed 1.5-second post-load wait. This may trigger IP blocks or overload third-party servers.
- **External input CSV is not versioned.** The filtered input file (`AggieLife Scraping - Filtered Relevant Clubs.csv`) must be prepared manually and is not included in the repository, making the Stage 2 pipeline non-reproducible without it.
- **Heuristic extraction.** Email addresses are found via regex, and leadership/board lines are identified by keyword matching (e.g., "president", "treasurer", "director"). Both approaches can produce false positives and false negatives.
- **No retry logic.** If a page load fails or times out, the club is logged as an error and skipped with no automatic retry.
- **Stage 1 runs non-headless.** `aggie_scraper.py` launches a visible browser window (`headless=False`), which requires a display environment.
- **Fixed wait times.** The 1.5-second post-navigation wait and the scroll delays in Stage 1 may be insufficient for slow connections or heavy single-page applications.
