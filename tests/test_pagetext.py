"""The page text the agent reads: long links cut short so a Google Maps results list fits."""

import threading

from lba import pagetext
from lba.config import Config
from lba.runner import JobRunner
from test_runner import FakeBrowser, make_server

# Two results copied from a real Google Maps search (lawn mowing in Gold Coast, 17-Dec-2026).
MAPS = """![](//www.google.com/images/branding/mapslogo/1x/GoogleMaps_Logo_WithLightOutline.png)

[Gold Coast Lawn Care](https://www.google.com/maps/place/Gold%2BCoast%2BLawn%2BCare/data%3D%214m7%213m6%211s0x6b911aa04333b15b%3A0x2b82a3c72e258d60%218m2%213d-28.0650222%214d153.192888%2116s%2Fg%2F11b8v9nzkp%2119sChIJW7EzQ6AakWsRYI0lLsejgis?authuser=0&hl=en&g_ep=EgoyMDI2MTIxNC4wIJJjKgBIAVAD&rclk=1)

Gold Coast Lawn Care

Open 24 hours · +61 434 764 482

[

Website](https://www.goldcoastlawncare.com.au/)



Directions

[Mat's Mowing and Maintenance](https://www.google.com/maps/place/Mat%27s%2BMowing%2Band%2BMaintenance/data%3D%214m7%213m6%211s0x4ab3f6754b64ec19%3A0xcfe873794e89a2bc%218m2%213d-27.9542216%214d153.3693614%2116s%2Fg%2F11z82q4r0s%2119sChIJGexkS3X2s0oRvKKJTnlz6M8?authuser=0&hl=en&g_ep=EgoyMDI2MTIxNC4wIJJjKgBIAVAD&rclk=1)

Mat's Mowing and Maintenance

Closed · Opens 7 AM · +61 410 208 177

Directions
"""


def test_compact_keeps_words_and_cuts_long_links():
    out = pagetext.compact(MAPS)
    assert len(out) < len(MAPS) / 2
    for words in ("Gold Coast Lawn Care", "+61 434 764 482", "[Website](https://www.goldcoastlawncare.com.au/)",
                  "Mat's Mowing and Maintenance", "+61 410 208 177"):
        assert words in out, words
    assert "GoogleMaps_Logo" not in out and "authuser" not in out and "\n\n\n" not in out
    assert pagetext.compact("[short](https://a.com/x?y=1)") == "[short](https://a.com/x?y=1)"


READ = ('Read the list.\n<tool_call>\n{"name": "computer_use", "arguments": {"action": '
        '"read_page_answer_question", "question": "Which have no Website link?"}}\n</tool_call>')
LONG = "Mat's Mowing and Maintenance, +61 410 208 177. " * 40      # about 1,900 characters
DONE = ('Done.\n<tool_call>\n{"name": "computer_use", "arguments": {"action": "terminate", '
        '"status": "success", "answer": "Mat\'s Mowing and Maintenance, +61 410 208 177"}}\n</tool_call>')


def test_read_page_answer_is_kept_whole():
    def pick(body, calls):
        return [READ, LONG, DONE][min(len(calls) - 1, 2)]

    srv, calls = make_server(pick=pick)
    browser = FakeBrowser()
    seen = []

    async def page_text():
        return pagetext.compact(MAPS)
    browser.get_page_markdown = page_text
    done, result = threading.Event(), {}
    runner = JobRunner(
        Config(max_steps=5),
        {"model": "Fara1.5-9B", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
        on_step=seen.append, ask=lambda q: "",
        on_done=lambda a, d: (result.update(answer=a), done.set()),
        on_error=lambda m, d: (result.update(error=m), done.set()),
        env_factory=lambda: browser)
    runner.start("Find leads")
    assert done.wait(60) and "error" not in result, result
    # The model's page-reading call got the short page text.
    asked = str(calls[1]["messages"])
    assert "+61 410 208 177" in asked and "authuser" not in asked
    # The whole answer went back to the agent, not cut at Fara's usual 1,000 characters.
    last = str(calls[2]["messages"])
    assert "truncated" not in last and last.count("+61 410 208 177") >= 40
    srv.shutdown()
