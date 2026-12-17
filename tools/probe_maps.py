"""One-off probe (run by hand on GitHub): opens a Google Maps search the way the leads job does
and prints what the agent's "read the page" action would get as text. Answers: does the results
list come through as text, does a Website link show, and does it fit in the 20,000 characters
the agent reads? Never changes the build."""

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.async_api import async_playwright
from fara.environments.playwright.webpage_text_utils import WebpageTextUtilsPlaywright

from lba import pagetext

URL = sys.argv[1] if len(sys.argv) > 1 else "https://www.google.com/maps/search/lawn+mowing+in+Gold+Coast"
PHONE = re.compile(r"\(?0\d\)?[ \d]{8,11}\d|04\d\d ?\d{3} ?\d{3}")


def report(tag, md):
    phones = PHONE.findall(md)
    first = PHONE.search(md)
    print(f"PROBE {tag}: {len(md)} chars, {len(set(phones))} phone numbers, "
          f"'Website' x{md.count('Website')}, first phone at char {first.start() if first else None}")


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False)
        page = await b.new_page(viewport={"width": 1440, "height": 900}, locale="en-AU",
                                timezone_id="Australia/Brisbane")
        await page.goto(URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(6000)
        print("PROBE url:", page.url[:120])
        print("PROBE title:", await page.title())
        tu = WebpageTextUtilsPlaywright()
        md = await tu.get_page_markdown(page)
        report("first screen", md)
        first = PHONE.search(md)
        if first:
            s = max(0, first.start() - 1500)
            print("PROBE excerpt >>>")
            print(md[s:s + 3500])
            print("<<< PROBE excerpt end")
        else:
            print("PROBE start of text >>>")
            print(md[:9000])
            print("<<< PROBE end")
        await page.mouse.move(200, 500)
        for i in range(6):
            await page.mouse.wheel(0, 900)
            await page.wait_for_timeout(2500)
        md2 = await tu.get_page_markdown(page)
        report("after 6 scrolls of the list", md2)
        report("after 6 scrolls, shortened", pagetext.compact(md2))
        print("PROBE full after scroll >>>")
        print(pagetext.compact(md2)[:3000])
        print("<<< PROBE end2")
        await page.screenshot(path="probe_maps.png")
        await b.close()

asyncio.run(main())
