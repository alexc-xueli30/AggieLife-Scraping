import asyncio
import csv
import re
from urllib.parse import urlparse

import pandas as pd
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

# =========================
# CONFIG
# =========================
INPUT_CSV = "AggieLife Scraping - Filtered Relevant Clubs.csv"
OUTPUT_LONG_CSV = "club_contacts_long.csv"
OUTPUT_SUMMARY_CSV = "club_contacts_summary.csv"

PAGE_TIMEOUT = 20000
MAX_INTERNAL_PAGES = 8

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)

ROLE_KEYWORDS = [
    "president", "vice president", "vp", "treasurer", "secretary",
    "director", "chair", "co-chair", "co chair", "officer",
    "board", "executive", "founder", "captain", "lead",
    "coordinator", "manager", "outreach", "marketing", "social",
    "webmaster", "recruitment", "membership", "finance"
]

RELEVANT_PAGE_KEYWORDS = [
    "about", "team", "leadership", "officer", "officers", "board",
    "contact", "join", "apply", "members", "staff", "exec",
    "executive", "sponsor", "sponsorship"
]

SOCIAL_MAP = {
    "instagram": ["instagram.com", "instagr.am"],
    "linkedin": ["linkedin.com"],
    "linktree": ["linktr.ee"],
    "facebook": ["facebook.com"],
    "discord": ["discord.gg", "discord.com"],
    "youtube": ["youtube.com", "youtu.be"],
    "tiktok": ["tiktok.com"],
    "x_twitter": ["twitter.com", "x.com"],
}

BAD_URL_PREFIXES = ("javascript:", "tel:", "#")


# =========================
# HELPERS
# =========================
def clean_text(text):
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def clean_multiline_text(text):
    if not text:
        return ""
    lines = [line.strip() for line in str(text).splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def is_valid_http_url(url):
    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def normalize_url(url):
    return clean_text(url)


def domain_of(url):
    try:
        return urlparse(url).netloc.lower().replace("www.", "")
    except Exception:
        return ""


def same_domain(url1, url2):
    return domain_of(url1) == domain_of(url2)


def classify_site_type(url):
    d = domain_of(url)
    if "aggielife.ucdavis.edu" in d:
        return "aggielife"
    if "linktr.ee" in d:
        return "linktree"
    if "carrd.co" in d:
        return "carrd"
    if "weebly.com" in d:
        return "weebly"
    if "sites.google.com" in d:
        return "google_site"
    if "wixsite.com" in d or d.endswith(".wixsite.com"):
        return "wix"
    return "external"


def classify_social(url):
    lower = url.lower()
    for social_type, patterns in SOCIAL_MAP.items():
        for pattern in patterns:
            if pattern in lower:
                return social_type
    return None


def extract_emails(text):
    return sorted(set(EMAIL_RE.findall(text or "")))


def looks_like_relevant_page(anchor_text, href):
    txt = clean_text(anchor_text).lower()
    href_lower = (href or "").lower()
    for kw in RELEVANT_PAGE_KEYWORDS:
        if kw in txt or kw in href_lower:
            return True
    return False


def looks_like_board_line(line):
    line_clean = clean_text(line)
    low = line_clean.lower()
    if len(line_clean) < 4 or len(line_clean) > 180:
        return False
    return any(role in low for role in ROLE_KEYWORDS)


def dedupe_rows(rows):
    seen = set()
    out = []
    for row in rows:
        key = (
            row.get("club_name", ""),
            row.get("source_url", ""),
            row.get("field_type", ""),
            row.get("label", ""),
            row.get("value", ""),
        )
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def safe_join(values, sep=" | "):
    vals = [clean_text(v) for v in values if clean_text(v)]
    vals = list(dict.fromkeys(vals))
    return sep.join(vals)


def take_best(values):
    vals = [clean_text(v) for v in values if clean_text(v)]
    vals = list(dict.fromkeys(vals))
    return vals[0] if vals else ""


# =========================
# PAGE SCRAPING
# =========================
async def safe_goto(page, url):
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
        await page.wait_for_timeout(1500)
        return True
    except PlaywrightTimeoutError:
        print(f"Timeout: {url}")
        return False
    except Exception as e:
        print(f"Failed: {url} -> {e}")
        return False


async def extract_page_data(page, url):
    ok = await safe_goto(page, url)
    if not ok:
        return {
            "final_url": url,
            "title": "",
            "visible_text": "",
            "anchors": []
        }

    data = await page.evaluate("""
    () => {
        const clean = s => (s || "").replace(/\\s+/g, " ").trim();

        const anchors = [...document.querySelectorAll("a[href]")].map(a => ({
            text: clean(a.innerText),
            href: a.href
        }));

        const visibleText = document.body ? document.body.innerText : "";
        const title = document.title || "";

        return {
            final_url: location.href,
            title,
            visible_text: visibleText,
            anchors
        };
    }
    """)
    return data


def parse_page_findings(club_name, website, source_url, site_type, page_data):
    rows = []

    visible_text = page_data.get("visible_text", "") or ""
    anchors = page_data.get("anchors", []) or []

    # Emails from visible text
    for email in extract_emails(visible_text):
        rows.append({
            "club_name": club_name,
            "website": website,
            "site_type": site_type,
            "source_url": source_url,
            "field_type": "email",
            "label": "email",
            "value": email,
        })

    # Board / leadership lines
    for raw_line in visible_text.splitlines():
        line = clean_text(raw_line)
        if looks_like_board_line(line):
            rows.append({
                "club_name": club_name,
                "website": website,
                "site_type": site_type,
                "source_url": source_url,
                "field_type": "person_or_role",
                "label": "board_or_leadership_line",
                "value": line,
            })

    # Anchor-based extraction
    for a in anchors:
        href = normalize_url(a.get("href", ""))
        text = clean_text(a.get("text", ""))

        if not href:
            continue
        if href.lower().startswith(BAD_URL_PREFIXES):
            continue

        # mailto
        if href.lower().startswith("mailto:"):
            email = href.replace("mailto:", "").split("?")[0].strip()
            if email:
                rows.append({
                    "club_name": club_name,
                    "website": website,
                    "site_type": site_type,
                    "source_url": source_url,
                    "field_type": "email",
                    "label": "mailto_email",
                    "value": email,
                })
            continue

        # socials
        social_type = classify_social(href)
        if social_type:
            rows.append({
                "club_name": club_name,
                "website": website,
                "site_type": site_type,
                "source_url": source_url,
                "field_type": "social",
                "label": social_type,
                "value": href,
            })

        # relevant pages
        if looks_like_relevant_page(text, href):
            rows.append({
                "club_name": club_name,
                "website": website,
                "site_type": site_type,
                "source_url": source_url,
                "field_type": "relevant_link",
                "label": text if text else "relevant_page",
                "value": href,
            })

        # external website if starting on AggieLife
        if site_type == "aggielife" and is_valid_http_url(href):
            if "aggielife.ucdavis.edu" not in domain_of(href):
                rows.append({
                    "club_name": club_name,
                    "website": website,
                    "site_type": site_type,
                    "source_url": source_url,
                    "field_type": "external_website",
                    "label": text if text else "external_website",
                    "value": href,
                })

    return dedupe_rows(rows)


async def scrape_aggielife_then_external(browser, club_name, website):
    all_rows = []
    page = await browser.new_page()

    try:
        # 1. scrape AggieLife page itself
        aggielife_data = await extract_page_data(page, website)
        agg_rows = parse_page_findings(
            club_name=club_name,
            website=website,
            source_url=website,
            site_type="aggielife",
            page_data=aggielife_data,
        )
        all_rows.extend(agg_rows)

        # 2. find best external website if any
        external_urls = [
            row["value"] for row in agg_rows
            if row["field_type"] == "external_website" and is_valid_http_url(row["value"])
        ]
        external_urls = list(dict.fromkeys(external_urls))

        # prefer non-social external websites
        filtered_external = []
        for u in external_urls:
            if classify_social(u) is None:
                filtered_external.append(u)

        if not filtered_external and external_urls:
            filtered_external = external_urls[:1]

        if filtered_external:
            external_website = filtered_external[0]
            ext_type = classify_site_type(external_website)
            ext_rows = await scrape_general_site(
                browser=browser,
                club_name=club_name,
                website=external_website,
                site_type=ext_type
            )
            all_rows.extend(ext_rows)

        return dedupe_rows(all_rows)

    finally:
        await page.close()


async def scrape_general_site(browser, club_name, website, site_type=None):
    if site_type is None:
        site_type = classify_site_type(website)

    page = await browser.new_page()
    all_rows = []
    visited = set()
    queue = [website]

    try:
        while queue and len(visited) < MAX_INTERNAL_PAGES:
            current_url = queue.pop(0)
            if current_url in visited:
                continue
            visited.add(current_url)

            print(f"  Visiting: {current_url}")

            page_data = await extract_page_data(page, current_url)

            rows = parse_page_findings(
                club_name=club_name,
                website=website,
                source_url=current_url,
                site_type=site_type,
                page_data=page_data,
            )
            all_rows.extend(rows)

            # Follow relevant internal pages only
            for row in rows:
                if row["field_type"] == "relevant_link":
                    next_url = row["value"]
                    if (
                        is_valid_http_url(next_url)
                        and same_domain(website, next_url)
                        and next_url not in visited
                        and next_url not in queue
                        and len(visited) + len(queue) < MAX_INTERNAL_PAGES
                    ):
                        queue.append(next_url)

        return dedupe_rows(all_rows)

    finally:
        await page.close()


# =========================
# SUMMARY BUILDING
# =========================
def build_summary(long_rows):
    by_club = {}

    for row in long_rows:
        club = row["club_name"]
        if club not in by_club:
            by_club[club] = {
                "club_name": club,
                "original_website": row.get("website", ""),
                "site_types_found": set(),
                "general_email": [],
                "other_emails": [],
                "instagram": [],
                "linkedin": [],
                "linktree": [],
                "facebook": [],
                "discord": [],
                "youtube": [],
                "tiktok": [],
                "x_twitter": [],
                "external_website": [],
                "contact_pages": [],
                "about_pages": [],
                "team_pages": [],
                "join_pages": [],
                "board_pages": [],
                "leadership_lines": [],
            }

        item = by_club[club]
        item["site_types_found"].add(row.get("site_type", ""))

        field_type = row.get("field_type", "")
        label = clean_text(row.get("label", "")).lower()
        value = clean_text(row.get("value", ""))

        if not value:
            continue

        if field_type == "email":
            if not item["general_email"]:
                item["general_email"].append(value)
            else:
                item["other_emails"].append(value)

        elif field_type == "social":
            if label in item:
                item[label].append(value)

        elif field_type == "external_website":
            item["external_website"].append(value)

        elif field_type == "relevant_link":
            low = label.lower()
            if "contact" in low:
                item["contact_pages"].append(value)
            elif "about" in low:
                item["about_pages"].append(value)
            elif "team" in low or "leadership" in low or "staff" in low:
                item["team_pages"].append(value)
            elif "join" in low or "apply" in low:
                item["join_pages"].append(value)
            elif "board" in low or "officer" in low or "exec" in low:
                item["board_pages"].append(value)
            else:
                # fallback bucket
                pass

        elif field_type == "person_or_role":
            item["leadership_lines"].append(value)

    summary_rows = []
    for _, item in by_club.items():
        summary_rows.append({
            "club_name": item["club_name"],
            "original_website": item["original_website"],
            "site_types_found": safe_join(sorted(item["site_types_found"])),
            "external_website": take_best(item["external_website"]),
            "general_email": take_best(item["general_email"]),
            "other_emails": safe_join(item["other_emails"]),
            "instagram": take_best(item["instagram"]),
            "linkedin": take_best(item["linkedin"]),
            "linktree": take_best(item["linktree"]),
            "facebook": take_best(item["facebook"]),
            "discord": take_best(item["discord"]),
            "youtube": take_best(item["youtube"]),
            "tiktok": take_best(item["tiktok"]),
            "x_twitter": take_best(item["x_twitter"]),
            "contact_page": take_best(item["contact_pages"]),
            "about_page": take_best(item["about_pages"]),
            "team_page": take_best(item["team_pages"]),
            "join_page": take_best(item["join_pages"]),
            "board_page": take_best(item["board_pages"]),
            "leadership_lines": safe_join(item["leadership_lines"]),
        })

    return summary_rows


# =========================
# MAIN
# =========================
async def main():
    df = pd.read_csv(INPUT_CSV)

    # Handle your actual column names
    possible_name_cols = ["Club Name", "club_name", "name", "Club name"]
    possible_site_cols = ["website", "Website", "url", "URL"]

    name_col = next((c for c in possible_name_cols if c in df.columns), None)
    website_col = next((c for c in possible_site_cols if c in df.columns), None)

    if not name_col or not website_col:
        raise ValueError(
            f"Could not find required columns. Found columns: {list(df.columns)}"
        )

    records = df.to_dict("records")
    all_rows = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        for i, row in enumerate(records, start=1):
            club_name = clean_text(row.get(name_col, ""))
            website = normalize_url(row.get(website_col, ""))

            print(f"\n[{i}/{len(records)}] {club_name}")
            print(f"Website: {website}")

            if not club_name:
                continue

            if not is_valid_http_url(website):
                all_rows.append({
                    "club_name": club_name,
                    "website": website,
                    "site_type": "invalid",
                    "source_url": "",
                    "field_type": "error",
                    "label": "invalid_website",
                    "value": website,
                })
                continue

            try:
                site_type = classify_site_type(website)

                if site_type == "aggielife":
                    rows = await scrape_aggielife_then_external(
                        browser=browser,
                        club_name=club_name,
                        website=website
                    )
                else:
                    rows = await scrape_general_site(
                        browser=browser,
                        club_name=club_name,
                        website=website,
                        site_type=site_type
                    )

                if rows:
                    all_rows.extend(rows)
                else:
                    all_rows.append({
                        "club_name": club_name,
                        "website": website,
                        "site_type": site_type,
                        "source_url": website,
                        "field_type": "note",
                        "label": "no_data_found",
                        "value": "",
                    })

            except Exception as e:
                all_rows.append({
                    "club_name": club_name,
                    "website": website,
                    "site_type": classify_site_type(website),
                    "source_url": website,
                    "field_type": "error",
                    "label": "scrape_failed",
                    "value": str(e),
                })
                print(f"Error scraping {club_name}: {e}")

        await browser.close()

    all_rows = dedupe_rows(all_rows)

    long_columns = [
        "club_name",
        "website",
        "site_type",
        "source_url",
        "field_type",
        "label",
        "value",
    ]

    with open(OUTPUT_LONG_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=long_columns)
        writer.writeheader()
        writer.writerows(all_rows)

    summary_rows = build_summary(all_rows)
    summary_columns = [
        "club_name",
        "original_website",
        "site_types_found",
        "external_website",
        "general_email",
        "other_emails",
        "instagram",
        "linkedin",
        "linktree",
        "facebook",
        "discord",
        "youtube",
        "tiktok",
        "x_twitter",
        "contact_page",
        "about_page",
        "team_page",
        "join_page",
        "board_page",
        "leadership_lines",
    ]

    with open(OUTPUT_SUMMARY_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=summary_columns)
        writer.writeheader()
        writer.writerows(summary_rows)

    print(f"\nDone.")
    print(f"Saved long output to: {OUTPUT_LONG_CSV}")
    print(f"Saved summary output to: {OUTPUT_SUMMARY_CSV}")


if __name__ == "__main__":
    asyncio.run(main())
