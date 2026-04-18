import asyncio
import csv
from playwright.async_api import async_playwright

URL = "https://aggielife.ucdavis.edu/club_signup?view=all&group_type=47470&category_tags="

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()

        print("Loading page...")
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(5000)

        try:
            buttons = page.locator("text=Load all")
            if await buttons.count() > 0:
                print("Clicking load all...")
                await buttons.first.click()
                await page.wait_for_timeout(10000)
        except Exception as e:
            print("Could not click load all:", e)

        for _ in range(8):
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(1500)

        print("Extracting clubs...")

        clubs = await page.evaluate("""
        () => {
          const clean = s => (s || "").replace(/\\s+/g, " ").trim();
          const results = [];
          const seen = new Set();

          const clubAnchors = [...document.querySelectorAll('a[href*="/club_signup"]')].filter(a => {
            const txt = clean(a.innerText);
            return txt &&
                   txt !== "Website" &&
                   txt !== "Mission" &&
                   txt !== "Email group officers" &&
                   !txt.startsWith("Load all") &&
                   txt !== "Home" &&
                   txt !== "Groups" &&
                   txt !== "Events" &&
                   txt !== "News" &&
                   txt !== "Forms" &&
                   txt !== "Using AggieLife";
          });

          for (const a of clubAnchors) {
            const name = clean(a.innerText);
            if (!name) continue;

            let card = a.closest("tr") || a.closest("li") || a.parentElement;
            let steps = 0;

            while (card && steps < 6) {
              const text = clean(card.innerText);
              if (text.includes("Website") && text.includes(name)) break;
              card = card.parentElement;
              steps++;
            }

            if (!card) continue;

            const text = clean(card.innerText);
            if (!text.includes("Website")) continue;

            let website = "";
            const links = [...card.querySelectorAll("a[href]")];
            for (const link of links) {
              if (clean(link.innerText) === "Website") {
                website = link.href || "";
                break;
              }
            }

            let contact = "";
            const m = text.match(/Contact:\\s*(.*?)(Lifetime membership|Archived|$)/i);
            if (m) {
              contact = clean(m[1]);
            }

            const key = name + "|||" + website;
            if (!seen.has(key)) {
              seen.add(key);
              results.push({
                name: name,
                contact: contact,
                website: website
              });
            }
          }

          return results;
        }
        """)

        print("Total extracted:", len(clubs))

        with open("clubs_clean.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["name", "contact", "website"])
            writer.writeheader()
            writer.writerows(clubs)

        print("Saved to clubs_clean.csv")
        print("First 10 rows:")
        for row in clubs[:10]:
            print(row)

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
