"""Taking control and handing back, with the real Fara loop, a pretend model and a
pretend browser. Also: a "prove you're human" page is always handed to you."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from test_runner import FakeBrowser

from lba.browser import BrowserSession
from lba.config import Config
from lba.control import NOTE, looks_like_check
from lba.runner import JobRunner


def call(action: dict, thought="ok") -> str:
    return f'{thought}\n<tool_call>\n{json.dumps({"name": "computer_use", "arguments": action})}\n</tool_call>'


def model(replies, slow_call=None, delay=0.0):
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            if slow_call == len(calls):
                time.sleep(delay)
            content = replies[min(len(calls) - 1, len(replies) - 1)]
            out = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                              "choices": [{"index": 0, "finish_reason": "stop",
                                           "message": {"role": "assistant", "content": content}}],
                              "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


def _text_of(body) -> str:
    out = []
    for m in body["messages"]:
        c = m["content"]
        if isinstance(c, str):
            out.append(c)
        else:
            out += [p.get("text", "") for p in c if isinstance(p, dict)]
    return "\n".join(out)


def _session(browser, drivers, turns):
    s = BrowserSession(Config(), env_factory=lambda: browser,
                       on_driver=lambda who, why: drivers.append((who, why)), on_turn=turns.append)
    s.start()
    assert s.ready.wait(10) and s.is_open, s.error
    return s


def _wait(pred, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_take_control_skips_the_planned_action_and_tells_the_agent():
    srv, calls = model([
        call({"action": "visit_url", "url": "https://one.example"}),
        call({"action": "visit_url", "url": "https://two.example"}),     # planned while you took over
        call({"action": "terminate", "status": "success", "answer": "All done."}),
    ], slow_call=2, delay=1.0)
    browser = FakeBrowser()
    drivers, turns, result, done = [], [], {}, threading.Event()
    s = _session(browser, drivers, turns)
    runner = JobRunner(Config(max_steps=10),
                       {"model": "m", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
                       on_step=lambda st: None, ask=lambda q: "",
                       on_done=lambda a, d: (result.update(a=a), done.set()),
                       on_error=lambda m, d: (result.update(e=m), done.set()), session=s)
    runner.start("Visit two sites")
    assert _wait(lambda: len(calls) == 2)          # the agent is thinking about step 2
    s.take_control()
    assert _wait(lambda: ("you", "") in drivers)
    time.sleep(1.5)                                # its plan comes back, but you're driving
    assert len(calls) == 2 and not done.is_set()
    s.hand_back()
    assert done.wait(20), "job never finished"
    assert result == {"a": "All done."}
    assert browser.visited == ["https://one.example"]          # the stale action was skipped
    assert NOTE in _text_of(calls[2])                          # and the agent was told you stepped in
    assert [d[0] for d in drivers] == ["agent", "you", "agent", "idle"]
    assert runner.busy() is False
    s.close()
    srv.shutdown()


class CheckPage:
    """A page that is Google's "unusual traffic" check until you fix it."""

    def __init__(self):
        self.url = "https://www.google.com/sorry/index?continue=x"
        self.frames = []
        from test_live import FakeContext
        self.context = FakeContext([])

    async def title(self):
        return "https://www.google.com/sorry/index"

    def is_closed(self):
        return False


def test_a_human_check_is_handed_to_you():
    srv, calls = model([call({"action": "terminate", "status": "success", "answer": "Searched."})])
    browser = FakeBrowser()
    browser._page = CheckPage()
    drivers, turns, result, done = [], [], {}, threading.Event()
    s = _session(browser, drivers, turns)
    runner = JobRunner(Config(max_steps=5),
                       {"model": "m", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "x"},
                       on_step=lambda st: None, ask=lambda q: "",
                       on_done=lambda a, d: (result.update(a=a), done.set()),
                       on_error=lambda m, d: (result.update(e=m), done.set()), session=s)
    runner.start("Search Google")
    assert _wait(lambda: turns)
    assert "prove you're a person" in turns[0]
    time.sleep(0.5)
    assert calls == []                              # the agent waits for you
    browser._page.url = "https://www.google.com/search?q=x"   # you passed the check
    s.hand_back()
    assert done.wait(20) and result == {"a": "Searched."}
    s.close()
    srv.shutdown()


def test_check_pages_are_recognised():
    assert looks_like_check("https://www.google.com/sorry/index?q=1", [], "")
    assert looks_like_check("https://shop.example", ["https://www.google.com/recaptcha/api2/anchor?k=1"], "Shop")
    assert looks_like_check("https://x.example", ["https://challenges.cloudflare.com/cdn-cgi/x"], "")
    assert looks_like_check("https://x.example", [], "Just a moment...")
    # An invisible reCAPTCHA on a normal page isn't a check for you.
    assert not looks_like_check("https://shop.example",
                                ["https://www.google.com/recaptcha/api2/anchor?k=1&size=invisible"], "Shop")
    assert not looks_like_check("https://www.bing.com/search?q=ufc", [], "ufc - Search")
