"""One-off probe (run by hand on GitHub's Windows machine) for "teach by showing".

It plays the part of Mike: real mouse clicks, typing and wheel scrolls in a real Chrome, with
the app's own recorder listening. Then it replays the recording with the app's own replay code.

1. A small test page: record, make a fill-in, replay with a new value.
2. Google Maps: record "plumbers in Coomera", then replay it for 3 other suburbs, no model.
3. Self-repair: spoil one recorded step so it can't be found; a stand-in for Fara clicks the
   right box with the mouse, and the recording learns the new box.

Prints PROBE lines; never changes the build."""

import asyncio
import copy
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.async_api import async_playwright

from lba import recorder

TEST_PAGE = """<!doctype html><html><body style="font:16px sans-serif">
<input id="q" placeholder="Search" style="width:300px"><button id="go"
onclick="document.getElementById('out').textContent='Searched: '+document.getElementById('q').value">Search</button>
<div id="out"></div>
<div id="list" style="height:200px;overflow:auto;border:1px solid #888">
""" + "".join(f"<p>Row {i}</p>" for i in range(60)) + "</div></body></html>"


class Env:
    def __init__(self, context, page):
        self._context, self._page = context, page


async def click_middle(page, locator):
    box = await locator.bounding_box()
    await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


async def test_page(context, page, rec):
    path = Path("probe_test.html").resolve()
    path.write_text(TEST_PAGE, encoding="utf-8")
    await page.goto(path.as_uri())
    await rec.start(Env(context, page))
    await click_middle(page, page.locator("#q"))
    await page.keyboard.type("blue shoes", delay=30)
    await click_middle(page, page.locator("#go"))
    await page.mouse.move(200, 150)
    box = await page.locator("#list").bounding_box()
    await page.mouse.move(box["x"] + 50, box["y"] + 100)
    for _ in range(3):
        await page.mouse.wheel(0, 300)
        await asyncio.sleep(0.2)
    await asyncio.sleep(1.2)
    acts = rec.stop()
    for a in acts:
        print("PROBE test-page step:", a.words(), "| target:", {k: v for k, v in a.target.items() if k in ("id", "text", "placeholder", "tag")})
    r = recorder.Recording("test", acts)
    print("PROBE test-page fill-in made:", r.make_blank("blue", "word1", "colour"))
    await page.goto("about:blank")
    await recorder.replay(Env(context, page), r, {"word1": "red"})
    print("PROBE test-page replay result:", await page.locator("#out").text_content(),
          "| list scrolled to", await page.locator("#list").evaluate("e => e.scrollTop"))


async def maps(context, page, rec):
    await page.goto("https://www.google.com/maps?hl=en", wait_until="domcontentloaded")
    await page.wait_for_timeout(5000)
    print("PROBE maps opened:", page.url[:90], "|", await page.title())
    for label in ("Accept all", "Reject all"):
        b = page.get_by_role("button", name=label)
        if await b.count():
            print("PROBE consent page shown; pressing", label)
            await b.first.click()
            await page.wait_for_timeout(3000)
            break
    await rec.start(Env(context, page))
    box = page.locator("input#searchboxinput, input[name=q], input[role=combobox]").first
    await click_middle(page, box)
    await page.keyboard.type("plumbers in Coomera", delay=40)
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(5000)
    feed = page.locator("[role=feed]").first
    fb = await feed.bounding_box() if await feed.count() else None
    if fb:
        await page.mouse.move(fb["x"] + fb["width"] / 2, fb["y"] + 200)
        for _ in range(3):
            await page.mouse.wheel(0, 600)
            await asyncio.sleep(0.6)
    await asyncio.sleep(1.5)
    acts = rec.stop()
    for i, a in enumerate(acts, 1):
        t = {k: v for k, v in a.target.items() if k in ("id", "label", "text", "placeholder", "role", "tag")}
        print(f"PROBE maps recorded {i}: {a.words()} | {t}")
    r = recorder.Recording("Maps leads", acts, question="")
    print("PROBE typed words offered:", recorder.typed_phrases(acts))
    for phrase in recorder.typed_phrases(acts):
        name, q, choices = recorder.guess_blank(phrase, {b.name for b in r.blanks})
        if name in ("business", "area"):
            r.make_blank(phrase, name, q, choices)
    print("PROBE fill-ins:", [(b.name, b.default) for b in r.blanks])
    for i, a in enumerate(r.acts, 1):
        print(f"PROBE maps saved step {i}: {a.words()}")
    for area in ("Nerang", "Robina", "Pimpama"):
        t0 = time.monotonic()
        fixed = await recorder.replay(Env(context, page), r, {"business": "plumbers", "area": area})
        names = await page.locator("[role=feed] [role=article]").evaluate_all(
            "els => els.slice(0, 3).map(e => e.getAttribute('aria-label'))")
        n = await page.locator("[role=feed] [role=article]").count()
        await page.screenshot(path=f"probe_replay_{area}.png")
        print(f"PROBE replay {area}: {time.monotonic() - t0:.1f}s, repaired {fixed}, "
              f"area in address: {area.lower() in page.url.lower()}, {n} results, first: {names}")
    return r


async def repair_test(context, page, rec, r):
    if r is None:
        return
    broken = copy.deepcopy(r)
    step = next(i for i, a in enumerate(broken.acts) if a.kind == "type")
    broken.acts[step].target = {"tag": "input", "id": "not-there-any-more", "css": "#not-there-any-more"}
    print("PROBE repair: spoiled step", step + 1, "->", broken.acts[step].words())

    async def stand_in_for_fara(act, answers):
        async def do_it():
            box = page.locator("input#searchboxinput, input[name=q], input[role=combobox]").first
            await click_middle(page, box)
            await page.keyboard.press("Control+A")
            await page.keyboard.type(recorder.fill(act.value, answers), delay=30)
        return await recorder.capture_one(rec, act.kind, do_it)

    fixed = await recorder.replay(Env(context, page), broken, {"business": "electricians", "area": "Southport"},
                                  repair=stand_in_for_fara, wait=4)
    print("PROBE repair fixed steps:", fixed, "| new target:",
          {k: v for k, v in broken.acts[step].target.items() if k in ("id", "label", "tag", "role")},
          "| address has southport:", "southport" in page.url.lower())
    fixed = await recorder.replay(Env(context, page), broken, {"business": "electricians", "area": "Ormeau"},
                                  wait=4)
    print("PROBE repair next run needs no fix:", fixed == [], "| address has ormeau:", "ormeau" in page.url.lower())


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False)
        context = await b.new_context(viewport={"width": 1440, "height": 900}, locale="en-AU",
                                      timezone_id="Australia/Brisbane")
        page = await context.new_page()
        rec = recorder.Recorder()
        try:
            await test_page(context, page, rec)
        except Exception as e:
            print("PROBE test-page FAILED:", type(e).__name__, e)
        r = None
        try:
            r = await maps(context, page, rec)
        except Exception as e:
            print("PROBE maps FAILED:", type(e).__name__, e)
            await page.screenshot(path="probe_replay_failed.png")
        try:
            await repair_test(context, page, rec, r)
        except Exception as e:
            print("PROBE repair FAILED:", type(e).__name__, e)
        await b.close()


asyncio.run(main())
