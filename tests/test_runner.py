"""Runs the real Fara agent loop end to end against a pretend model server and a
pretend browser, so the wiring (steps, questions, answers, run folder) is checked
without a graphics card."""

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from PIL import Image

from fara.environments.computer import BrowserEnvironment, PageContext

from lba.config import Config
from lba.runner import JobRunner, describe

REPLIES = [
    'I should open the site.\n<tool_call>\n{"name": "computer_use", "arguments": {"action": "visit_url", "url": "https://example.com"}}\n</tool_call>',
    'The next step is a purchase, so I must ask.\n<tool_call>\n{"name": "computer_use", "arguments": {"action": "ask_user_question", "question": "Buy it for $5?"}}\n</tool_call>',
    'User said no, so I finish.\n<tool_call>\n{"name": "computer_use", "arguments": {"action": "terminate", "status": "success", "answer": "Price is $5, not bought."}}\n</tool_call>',
]


def _split(reply: str) -> dict:
    """The same reply the way Ollama can send it: thinking in its own field and the
    tool call as structured data, with the text itself empty."""
    thoughts, rest = reply.split("<tool_call>\n")
    call = json.loads(rest.split("\n</tool_call>")[0])
    return {"role": "assistant", "content": "", "reasoning": thoughts.strip(),
            "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": call["name"], "arguments": json.dumps(call["arguments"])}}]}


def make_server(split=False, pick=None):
    """pick(body, calls) can choose the reply; by default the replies above play in order."""
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            content = pick(body, calls) if pick else REPLIES[min(len(calls) - 1, len(REPLIES) - 1)]
            message = _split(content) if split else {"role": "assistant", "content": content}
            out = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                              "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                              "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


class FakeBrowser(BrowserEnvironment):
    def __init__(self):
        super().__init__()
        self.url = "about:blank"
        self.visited = []

    @property
    def os_type(self):
        from fara.environments.computer import OSType
        return OSType.LINUX

    async def initialize(self, **kw): pass
    async def close(self): pass

    async def get_screenshot(self):
        buf = io.BytesIO()
        Image.new("RGB", (1440, 900), (240, 240, 240)).save(buf, "PNG")
        return buf.getvalue()

    async def get_observation(self):
        return await self.get_screenshot()

    async def get_page_context(self):
        return PageContext(url=self.url, page_info="")

    async def goto_url(self, url):
        self.url = url
        self.visited.append(url)

    async def go_back(self): pass
    async def left_click(self, x, y): pass
    async def right_click(self, x, y): pass
    async def double_click(self, x, y): pass
    async def mouse_move(self, x, y): pass
    async def key(self, keys): pass
    async def type(self, text): pass
    async def wait(self, d): pass
    async def scroll(self, pixels): pass
    async def left_click_drag(self, end_x, end_y): pass


import pytest


@pytest.mark.parametrize("split", [False, True], ids=["plain-reply", "ollama-style-reply"])
def test_full_job_with_question(split):
    srv, calls = make_server(split)
    browser = FakeBrowser()
    steps, questions, result = [], [], {}
    done = threading.Event()

    def ask(q):
        questions.append(q)
        return "No, don't buy it. Just tell me the price."

    runner = JobRunner(
        Config(max_steps=10),
        {"model": "Fara1.5-9B", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
        on_step=steps.append, ask=ask,
        on_done=lambda a, d: (result.update(answer=a, dir=d), done.set()),
        on_error=lambda m, d: (result.update(error=m), done.set()),
        env_factory=lambda: browser)
    run_dir = runner.start("Find the price on example.com")
    assert done.wait(60), "job never finished"
    assert "error" not in result, result
    assert result["answer"] == "Price is $5, not bought."
    assert questions == ["Buy it for $5?"]
    assert browser.visited == ["https://example.com"]
    assert [s.action for s in steps] == ["Open https://example.com", "Ask you: Buy it for $5?", "Done"]
    assert steps[0].screenshot and steps[0].screenshot.exists()
    assert (run_dir / "answer.txt").read_text() == "Price is $5, not bought."
    # The model got the screenshot as an image and temperature 0.
    first = calls[0]
    assert first["temperature"] == 0
    assert any(isinstance(m["content"], list) and any(p.get("type") == "image_url" for p in m["content"])
               for m in first["messages"])
    srv.shutdown()


def test_stop_reports_stopped():
    import asyncio
    srv, _ = make_server()
    result, done = {}, threading.Event()

    class SlowBrowser(FakeBrowser):
        async def initialize(self, **kw):
            await asyncio.sleep(30)

    runner = JobRunner(Config(), {"model": "m", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
                       on_step=lambda s: None, ask=lambda q: "", on_done=lambda a, d: done.set(),
                       on_error=lambda m, d: (result.update(error=m), done.set()),
                       env_factory=SlowBrowser)
    runner.start("anything")
    import time
    time.sleep(0.5)
    runner.stop()
    assert done.wait(10)
    assert result["error"] == "Stopped."
    srv.shutdown()


def test_describe_plain_words():
    assert describe({"action": "type", "text": "ufc odds"}) == 'Type "ufc odds"'
    assert describe({"action": "key", "keys": ["Control", "l"]}) == "Press Control+l"
    assert describe({"action": "web_search", "query": "x"}) == 'Search for "x"'


def test_job_streams_live_view():
    from test_live import FakeContext, FakePage
    srv, _ = make_server()
    log, frames, done, result = [], [], threading.Event(), {}

    class LiveBrowser(FakeBrowser):
        def __init__(self):
            super().__init__()
            self._page = FakePage(FakeContext(log))

    runner = JobRunner(Config(max_steps=10),
                       {"model": "m", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
                       on_step=lambda s: None, ask=lambda q: "Go ahead.",
                       on_done=lambda a, d: done.set(), on_error=lambda m, d: (result.update(e=m), done.set()),
                       on_frame=frames.append, env_factory=LiveBrowser)
    runner.start("Find the price")
    assert done.wait(60) and "e" not in result
    assert log[0][0] == "Page.startScreencast"     # live view started with the browser
    assert log[-1] == ("detach", None)              # and stopped when the job ended
    srv.shutdown()


CLICK = ('Look further.\n<tool_call>\n{"name": "computer_use", "arguments": '
         '{"action": "left_click", "coordinate": [450, 38]}}\n</tool_call>')
SUM_UP = ('Out of steps, so I answer.\n<tool_call>\n{"name": "computer_use", "arguments": '
          '{"action": "terminate", "status": "success", "answer": "Found 2: Ace Plumbing 0400 111 222, '
          'Bob\'s Pipes 0400 333 444. 3 still missing."}}\n</tool_call>')


def _run(pick, steps=4):
    srv, calls = make_server(pick=pick)
    result, done = {}, threading.Event()
    runner = JobRunner(Config(max_steps=steps),
                       {"model": "m", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
                       on_step=lambda s: None, ask=lambda q: "",
                       on_done=lambda a, d: (result.update(answer=a), done.set()),
                       on_error=lambda m, d: (result.update(error=m), done.set()),
                       env_factory=FakeBrowser)
    runner.start("Find 5 plumbers with no website")
    assert done.wait(60), "job never finished"
    srv.shutdown()
    assert "error" not in result, result
    return result["answer"], calls


def test_out_of_steps_sums_up_what_it_found():
    def pick(body, calls):
        asked = "run out of steps" in json.dumps(body["messages"])
        return SUM_UP if asked else CLICK
    answer, calls = _run(pick)
    assert answer.startswith("Ran out of steps (4) before finishing. What it found so far:")
    assert "Ace Plumbing 0400 111 222" in answer and "clicked" not in answer.lower()
    assert len(calls) == 5          # 4 steps, then one to sum up


def test_out_of_steps_with_no_summary_says_so():
    answer, calls = _run(lambda body, calls: CLICK)
    assert answer.startswith("Ran out of steps (4) before finishing, and it couldn't sum up")
    assert len(calls) == 4 + 3
