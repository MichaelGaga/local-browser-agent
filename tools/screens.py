"""Opens the real window on Windows with real Chrome in it, runs a real job against a stand-in model,
and photographs the screen on every page and pop-up. Run on GitHub: python tools/screens.py 100 (or 125).

Pictures are printed as text in the log. Lines that start CHECK say whether the parts that can only be
seen on a real screen worked: Chrome drawn in the pane, and gone when another page is open.
"""

import base64
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCALE = sys.argv[1] if len(sys.argv) > 1 else "100"
os.environ["QT_SCALE_FACTOR"] = str(int(SCALE) / 100)
HOME = Path(tempfile.mkdtemp(prefix="lba-screens-"))
os.environ["LBA_HOME"] = str(HOME)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lba import batch, history, recorder  # noqa: E402
from lba.config import Config  # noqa: E402
from lba.dates import stamp  # noqa: E402
from lba.paths import browsers_dir, leads_dir, runs_dir  # noqa: E402

from PySide6.QtCore import QBuffer, QIODevice, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SITE = "https://en.wikipedia.org/wiki/Coomera,_Queensland"
JOB = "Go to Wikipedia's page about Coomera, Queensland and tell me which council it's in and its population."
ANSWER = ("**Coomera is in the City of Gold Coast.**\n\n- **Council:** City of Gold Coast\n"
          "- **State:** Queensland, Australia\n\nThe page lists the latest census population in the box on the right.")


def call(thought, **args):
    return thought + "\n<tool_call>\n" + json.dumps({"name": "computer_use", "arguments": args}) + "\n</tool_call>"


REPLIES = [call("I'll open the Wikipedia page for Coomera directly.", action="visit_url", url=SITE),
           call("The page is open. The facts are in the box on the right, so I'll scroll down a little.",
                action="scroll", pixels=-400, coordinate=[700, 500]),
           call("I can see the council and the population. I'll check the next section too.",
                action="scroll", pixels=-300, coordinate=[700, 500]),
           call("I have what I need.", action="terminate", status="success", answer=ANSWER)]
turn = {"n": 0, "wait": 4.0}


class Model(BaseHTTPRequestHandler):
    """Answers like a llama.cpp server that runs Fara."""

    def log_message(self, *a):
        pass

    def _send(self, body, code=200):
        out = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self._send({"data": [{"id": "Fara1.5-9B"}]} if self.path == "/v1/models" else {}, 200 if "v1" in self.path else 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "What colour" in json.dumps(body):
            text = "Red"
        else:
            time.sleep(turn["wait"])
            text = REPLIES[min(turn["n"], len(REPLIES) - 1)]
            turn["n"] += 1
        self._send({"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def seed(port: int) -> None:
    """A lived-in copy of the app: settings from 0.5.3, saved jobs, recordings, leads and past jobs."""
    (browsers_dir() / "chromium-0").mkdir(parents=True)
    cfg = Config(server_mode="remote", server_address=f"127.0.0.1:{port}", start_page=SITE.replace("Coomera,_Queensland", "Gold_Coast,_Queensland"),
                 guide_done=["setup", "type", "run", "watch", "answer"])
    for text in ("Go to bom.gov.au and tell me tomorrow's Gold Coast forecast",
                 "Open my Trello board and list the cards that are due this week",
                 "Check the price of an RTX 4090 on scorptec.com.au and tell me if it's in stock"):
        cfg.saved_jobs.append({"title": text[:24].rsplit(" ", 1)[0] + "…", "text": text})
    cfg.save()
    acts = [recorder.Act("open", value="https://www.google.com/maps"),
            recorder.Act("click", {"tag": "input", "label": "Search Google Maps"}),
            recorder.Act("type", {"tag": "input", "label": "Search Google Maps"}, "plumbers in Coomera"),
            recorder.Act("key", {"tag": "input", "label": "Search Google Maps"}, "Enter")]
    rec = recorder.Recording("Maps leads", acts, question=recorder.MAPS_QUESTION)
    rec.make_blank("plumbers", "business", "What kind of business?", recorder.TRADES)
    rec.make_blank("Coomera", "area", "Which suburb?", recorder.SUBURBS)
    rec.save()
    for trade, n in (("plumbers", 14), ("lawn mowing", 6), ("electricians", 9)):
        batch.LeadsSheet(trade, leads_dir()).add(
            [batch.Lead(f"Example {trade} {i}", "Robina", f"0400 000 {i:03d}") for i in range(n)], trade, "Robina")
    for day, title, answer, ok in (
            (22, "Go to bom.gov.au and tell me tomorrow's Gold Coast forecast", "Partly cloudy, 21 to 29 degrees.", True),
            (21, "Leads batch: plumbers in Robina", "Example plumbers 1 | Robina | 0400 000 001", True),
            (20, "Go to sportsbet.com.au and find the current odds for a fight", "Stopped.", False)):
        when = datetime(2026, 12, day, 9, 12 + day)
        history.save(runs_dir() / f"{stamp(when)} - {title[:30].replace(':', '')}", title=title, job=title, answer=answer,
                     ok=ok, took="1 min 12 sec", steps=[])


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    seed(srv.server_port)
    from lba.ui import dialogs, main_window as mw

    app = QApplication(sys.argv)
    w = mw.MainWindow()
    w.showMaximized()

    def pump(secs, until=lambda: False):
        end = time.time() + secs
        while time.time() < end and not until():
            app.processEvents()
            time.sleep(0.02)
        return until()

    def shot(name, wait=0.7):
        pump(wait)
        img = QGuiApplication.primaryScreen().grabWindow(0).toImage()
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "JPG", 90)
        text = base64.b64encode(bytes(buf.data())).decode()
        print(f"==PICTURE {SCALE}-{name}.jpg==")
        for i in range(0, len(text), 1000):        # short lines, sent as they go, so the log drops none
            print("==B64 " + text[i:i + 1000], flush=True)
        print("==END==", flush=True)
        return img

    def check(what, ok):
        print(f"CHECK {'OK  ' if ok else 'FAIL'} {SCALE}% {what}", flush=True)

    def modal(name, open_it):
        """Photograph a pop-up, then close it."""
        def later():
            try:
                shot(name, 0.6)
            finally:
                box = app.activeModalWidget()
                if box:
                    box.reject()
        QTimer.singleShot(900, later)
        open_it()

    pump(60, lambda: w.state == "ready" and w.shot.direct)
    print("window", w.size().toTuple(), "pane", w.shot.size().toTuple(), "page drawn at", w.shot._img_rect.getRect(),
          "status:", w.status.text())
    check("the stand-in model connected", w.state == "ready")
    pump(3)
    shot("01-whats-new")
    w.guide.bubble.button.click()
    if SCALE == "125":                         # the page tips are photographed at 100% only
        w.cfg.guide_done += [s.key for s in w.guide.steps if s.page != "drive"]
    pump(1)
    check("Chrome itself is drawn in the pane", w.shot.direct)
    shot("02-drive-ready")

    w.job.setPlainText(JOB)
    w.run_btn.click()
    pump(60, lambda: w.steps.count() >= 2)
    shot("03-agent-driving", 1.5)
    check("steps arrive while the agent drives", w.steps.count() >= 2 and w.who == "agent")
    w._step_clicked(w.steps.item(1))
    shot("04-looking-at-a-step")
    w.live_btn.click()
    w.control_btn.click()
    pump(3, lambda: w.who == "you")
    check("Take control", w.who == "you")
    shot("05-you-driving")
    w.control_btn.click()
    pump(60, lambda: w.answer_window is not None and w.answer_window.isVisible())
    check("the job finished with its answer", "City of Gold Coast" in w.answer_text)
    shot("06-answer-window", 1.2)
    w.answer_window.close()
    shot("07-drive-done")
    w._show_driver("you", "This page wants you to prove you're a person")
    shot("08-your-turn")
    w._show_driver("idle", "")

    w.address.setText(SITE)
    w._go_address()
    pump(5)
    w.record_btn.click()
    pump(1.5)
    w.browser.mouse("press", 0.31, 0.035)      # Wikipedia's search box
    w.browser.mouse("release", 0.31, 0.035)
    pump(0.6)
    w.browser.type_text("Robina plumbers")
    shot("09-recording", 1.2)
    check("typing is written down while recording", w.steps.count() == 3)
    modal("10-save-recording", lambda: (w.record_btn.click(), pump(4)))
    pump(1)

    pane = w.shot
    for name, page in (("11-jobs", "jobs"), ("12-leads", "leads"), ("13-history", "history"), ("14-settings", "settings")):
        w.go(page)
        img = shot(name)
        check(f"Chrome is out of the way on {page}", not pane.isVisible() and not (pane.thumb and pane.thumb._last[4]))
        if page == "history":
            check("the job that just ran is at the top of History", "Coomera" in w.history.panel.text.toPlainText())
        del img
    w.go("leads")
    w.leads.trade.showPopup()
    shot("12b-leads-list-open")
    w.leads.trade.hidePopup()
    w.go("settings")
    w.settings.here.click()
    shot("15-settings-this-pc")
    w.settings.load()
    w.batch = w.leads.make()
    w.batch.done, w.batch.found = 3, [None] * 11
    w.go("leads")
    w.set_state("working")
    shot("16-leads-running")
    w.batch = None
    w.set_state("ready")
    w.go("drive")
    pump(1)
    check("Chrome comes back on the Drive page", w.shot.direct)

    modal("17-quick-job", lambda: dialogs.FillDialog(w, mw.quick_jobs.BUILT_IN[0]).exec())
    modal("18-agent-asks", lambda: dialogs.AskDialog(w, "The cart total is $42.50 with delivery. Should I place the order?").answer())
    modal("19-first-open", lambda: dialogs.WhereDialog(w, w.cfg).exec())
    w._on_setup_progress(0.42, "Model (Fara 1.5 9B, 6-bit): 3.6 GB of 8.6 GB")
    shot("20-setting-up")
    w._on_server_failed("Couldn't reach 10.0.0.111:11434. On the PC with the graphics card, check that it's on, that "
                        "Ollama is running, and that \"Expose Ollama to the network\" is on in Ollama's settings.")
    w.update_bar.say("Local Browser Agent 0.6.1 is ready. You have 0.6.0.", "now", "later")
    shot("21-problem-and-update")
    w.notice.done()
    w.update_bar.hide()
    w.set_state("ready", "Connected")
    w.cfg.guide_done.clear()
    w.job.clear()
    w.jobs_started = w.jobs_finished = 0
    w.guide.restart()
    shot("22-guide-type")
    w.jobs_started = 1
    shot("23-guide-watch")
    w.cfg.guide_done.extend(s.key for s in w.guide.steps)
    w.showNormal()
    w.resize(1100, 680)
    pump(0.5)
    shot("24-small-window", 1)
    w.close()
    srv.shutdown()
    print(f"SCREENS DONE {SCALE}")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    os._exit(code)
