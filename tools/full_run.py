"""Uses the installed app like a person would, with real clicks and typing. Windows only; see full-run.yml.

    python tools/full_run.py "path to Local Browser Agent.exe"          a stand-in for the model, every page used
    python tools/full_run.py "path to Local Browser Agent.exe" real     the real Fara model, in Ollama on this PC

The websites are small pages of our own on this PC, so nothing outside is touched."""

import base64
import ctypes
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab  # noqa: E402
from pywinauto import Desktop, keyboard, mouse  # noqa: E402

from tools.stand_in import call, serve  # noqa: E402

DATA = Path(os.environ["LOCALAPPDATA"]) / "Local Browser Agent"
LEADS = Path.home() / "Documents" / "Local Browser Agent leads"
PAGE_W, PAGE_H = 1440, 900                    # the page's size, as in lba/browser.py
MODEL_PORT = 18080
desk = Desktop(backend="uia")
app = model = None                            # the app and the stand-in model, while they run

BIG = "position:absolute;left:100px;width:500px;height:60px;font-size:22px;"
PAGES = {
    "/": f"""<title>Pretend Cafe</title><h1>Pretend Cafe</h1><form action="/found">
<input name=q aria-label="Search the menu" style="{BIG}top:120px"><button style="{BIG}top:200px">Search</button></form>
<p style="position:absolute;top:300px;left:100px;font-size:34px">Opening hours: 7 am to 2 pm, Monday to Saturday.</p>""",
    "/found": "<title>Found</title><h1>Menu search</h1><p>Flat white, five dollars.</p>",
}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        out = ("<!doctype html><meta charset=utf-8>" + PAGES.get(self.path.split("?")[0], "")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


# ---------- the stand-in model ----------

def words(message) -> str:
    c = message.get("content") or ""
    return c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))


def reply(messages) -> str:
    said = [words(m) for m in messages if m["role"] == "user"]
    turn = sum(m["role"] == "assistant" for m in messages)
    job = next((t for t in said if "http" in t or "buy" in t), " ".join(said))
    time.sleep(1.5)
    where = re.search(r"/maps/search/\S+?\+in\+(\S+)", " ".join(said))
    if where:
        area = where.group(1).replace("+", " ")
        return call("The list is read.", action="terminate", status="success",
                    answer=f"Pretend Plumbing {area} | {area} | 0400 00{ord(area[0]):04d}\nNo Phone {area} | {area} | not shown")
    if "buy" in job:
        if turn == 0:
            return call("This would spend money, so I must ask.", action="ask_user_question",
                        question="Buy one flat white for $5?")
        return call("They said yes.", action="terminate", status="success", answer="Bought one flat white for $5.")
    steps = [call("I'll open the cafe's page.", action="visit_url", url=SITE_URL),
             call("I'll look a little further down.", action="scroll", pixels=-200, coordinate=[700, 500]),
             call("Back up to the hours.", action="scroll", pixels=200, coordinate=[700, 500]),
             call("I have it.", action="terminate", status="success",
                  answer="The cafe is open **7 am to 2 pm**, Monday to Saturday.")]
    return steps[min(turn, 3)]


# ---------- hands and eyes ----------

def picture(name: str) -> None:
    out = io.BytesIO()
    ImageGrab.grab().save(out, "JPEG", quality=88)
    text = base64.b64encode(out.getvalue()).decode()
    print(f"==PICTURE {name}.jpg==")
    for i in range(0, len(text), 1000):
        print("==B64 " + text[i:i + 1000], flush=True)
    print("==END==", flush=True)


def ok(what: str) -> None:
    print(f"CHECK OK   {what}", flush=True)


def wait(ready, what: str, seconds: float = 30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            got = ready()
            if got:
                return got
        except Exception:  # noqa: BLE001 - the window is still drawing
            pass
        time.sleep(0.4)
    raise AssertionError(f"waited {seconds:.0f} s for: {what}")


def name_of(w) -> str:
    return w.window_text().strip()


class App:
    def __init__(self, exe: str):
        self.run = subprocess.Popen([exe])  # noqa: S603
        self.win = desk.window(title_re=r"Local Browser Agent.*\d", process=self.run.pid, top_level_only=True)
        self.win.wait("visible", 90)
        time.sleep(2)

    def windows(self) -> list:
        return [w for w in desk.windows(process=self.run.pid) if w.is_visible()]

    def pop_up(self, title: str, seconds: float = 30):
        """A pop-up is its own window, or one inside the main window's tree."""
        return wait(lambda: next((w for w in self.windows() + self.win.descendants(control_type="Window")
                                  if name_of(w) == title), None), f"the pop-up {title!r}", seconds)

    def no_pop_up(self, title: str) -> bool:
        return not any(name_of(w) == title for w in self.windows() + self.win.descendants(control_type="Window"))

    def all(self, name: str, root=None, kinds=("Button", "CheckBox", "RadioButton", "TabItem")) -> list:
        root = root or self.win
        return [w for k in kinds for w in root.descendants(control_type=k)
                if name_of(w).startswith(name) and w.is_visible()]

    def press(self, name: str, root=None, which: int = 0, seconds: float = 30) -> None:
        found = wait(lambda: [w for w in self.all(name, root) if w.is_enabled()], f"the {name!r} button", seconds)
        found[which].click_input()
        time.sleep(0.5)

    def box(self, name: str, root=None):
        def look():
            for k in ("Edit", "Document", "ComboBox", "Spinner"):
                for w in (root or self.win).descendants(control_type=k):
                    if w.is_visible() and name_of(w).startswith(name):
                        return w
            for w in (root or self.win).descendants():
                if w.is_visible() and w.element_info.name.startswith(name) and w.element_info.control_type in (
                        "Edit", "Document", "Spinner", "ComboBox"):
                    return w
            return None
        return wait(look, f"the {name!r} box")

    def type_in(self, box, text: str) -> None:
        box.click_input()
        keyboard.send_keys("^a{DELETE}")
        keyboard.send_keys(re.sub(r"([+^%~(){}\[\]])", r"{\1}", text), with_spaces=True, pause=0.01)
        time.sleep(0.3)

    def texts(self, root=None) -> list:
        return [name_of(w) for w in (root or self.win).descendants() if w.is_visible()]

    def says(self, text: str, root=None) -> bool:
        return any(text in t for t in self.texts(root))

    def wait_says(self, text: str, seconds: float = 30, root=None):
        try:
            return wait(lambda: self.says(text, root), f"the words {text!r}", seconds)
        except AssertionError:
            print("The window says:", [t for t in self.texts() if t][:80], flush=True)
            raise

    def on_page(self, x: int, y: int) -> None:
        """A real click on the browser page, at the page's own pixels."""
        pane = wait(lambda: next(w for w in self.win.descendants() if w.element_info.name == "The browser's page"),
                    "the browser's page").rectangle()
        scale = min(pane.width() / PAGE_W, pane.height() / PAGE_H)
        left = pane.left + (pane.width() - PAGE_W * scale) / 2
        mouse.click(coords=(round(left + x * scale), round(pane.top + y * scale)))
        time.sleep(0.8)

    def job(self, text: str) -> None:
        self.press("Drive")
        self.type_in(self.box("Job for the agent"), text)
        self.press("Run job")

    def answer(self, words_: str, seconds: float = 90) -> None:
        """Waits for the answer window, checks what it says and closes it."""
        w = self.pop_up("Answer", seconds)
        wait(lambda: words_ in " ".join(self.texts(w) + [e.get_value() if hasattr(e, "get_value") else "" for e in
                                                         w.descendants(control_type="Edit")]
                                        + [d.iface_text.DocumentRange.GetText(-1) for d in
                                           w.descendants(control_type="Document")]), f"the answer {words_!r}", 15)
        time.sleep(0.5)
        self.press("Close", w, which=-1)
        wait(lambda: self.no_pop_up("Answer"), "the answer window to close")

    def close(self) -> None:
        self.win.close()
        self.run.wait(40)


def lock(path: Path):
    """Holds a file the way Excel does: others may read it, not write it."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(str(path), 0xC0000000, 1, None, 3, 0, None)
    assert h and h != ctypes.c_void_p(-1).value, "couldn't lock the file"
    return lambda: k.CloseHandle(ctypes.c_void_p(h))


def our_chrome() -> list:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | Where-Object { $_.CommandLine "
                          "-like '*Local Browser Agent*' } | ForEach-Object { $_.ProcessId }"],
                         capture_output=True, text=True, timeout=60).stdout
    return [int(x) for x in out.split()]


def config() -> dict:
    return json.loads((DATA / "config.json").read_text())


def rows(path: Path) -> list:
    return path.read_text(encoding="utf-8-sig").splitlines()[1:]


# ---------- every page, with a stand-in model ----------

def first_open() -> None:
    global app, model
    assert not DATA.exists(), "not a clean PC"
    model = serve(reply, MODEL_PORT)

    app = App(EXE)
    where = app.pop_up("Where does the model run?")
    picture("01-first-open")
    app.press("On another PC", where)
    app.type_in(app.box("Address of the other PC", where), f"127.0.0.1:{MODEL_PORT}")
    app.press("Continue", where)
    started = time.monotonic()
    app.wait_says("Connected to", 400)
    ok(f"first run: picks the other PC, downloads its browser and is ready ({time.monotonic() - started:.0f} s)")
    app.wait_says("Type a job")
    picture("02-ready")
    app.press("Hide guide")


def typed_early() -> None:
    app.type_in(app.box("Address"), SITE_URL.removeprefix("http://"))         # the browser is still opening
    keyboard.send_keys("{ENTER}")
    wait(lambda: app.box("Address").get_value().startswith("http://localhost"), "the page typed while it opened", 40)
    time.sleep(3)
    picture("03-localhost")
    ok("an address typed while the browser is opening isn't lost")


def a_job() -> None:
    app.job("Find the opening hours at http://pretend.cafe")
    app.press("Take control", seconds=30)
    app.wait_says("You're driving")
    picture("04-you-driving")
    app.press("Hand back")
    app.answer("7 am to 2 pm", 120)
    ok("a job runs, hands over and back, and gives its answer")


def asks_first() -> None:
    app.job("Please buy a flat white")
    ask = app.pop_up("The agent needs your OK", 60)
    keyboard.send_keys("{ENTER}")
    time.sleep(1)
    assert not app.no_pop_up("The agent needs your OK"), "a stray Enter said yes to buying"
    picture("05-asks-first")
    app.press("Go ahead", ask)
    app.answer("Bought one flat white")
    ok("it asks before buying, and a stray Enter doesn't say yes")


def saved_job() -> None:
    app.type_in(app.box("Job for the agent"), "Find the hours again at http://pretend.cafe")
    app.press("Save this job")
    app.press("Jobs")
    app.wait_says("Your saved jobs (1 of 8)")
    picture("06-jobs")
    app.press("Run", wait(lambda: app.win, "the window"), which=-1)
    app.answer("7 am to 2 pm", 120)
    ok("a saved job runs from the Jobs page")


def recording() -> None:
    app.type_in(app.box("Address"), SITE_URL)
    keyboard.send_keys("{ENTER}")
    time.sleep(2)
    app.press("Record")
    app.wait_says("Recording")
    app.on_page(300, 150)
    keyboard.send_keys("flat white", with_spaces=True, pause=0.05)
    time.sleep(1)
    app.on_page(300, 230)
    time.sleep(2)
    picture("07-recording")
    app.press("Stop recording")
    save = app.pop_up("Save your recording")
    picture("08-save-recording")
    app.press("white", save)
    app.press("Save recording", save)
    rec = json.loads(next((DATA / "recordings").glob("*.json")).read_text(encoding="utf-8"))
    kinds = [a["kind"] for a in rec["acts"]]
    assert kinds == ["open", "click", "type", "click"], kinds
    assert rec["blanks"] and rec["blanks"][0]["default"] == "white", rec["blanks"]
    app.press("Jobs")
    for n in range(2):                         # twice in a minute: each needs its own place in History
        app.press("Replay")
        fill = app.pop_up("My recording")
        app.press("Replay", fill)
        app.answer("Replayed", 60)
        app.press("Jobs")
    ok("a job shown once is recorded and replays, twice in a row")


def leads() -> None:
    app.press("Leads")
    app.press("Untick all")
    for place in ("Coomera", "Nerang", "Robina"):
        app.press(place)
    sheet = LEADS / "plumbers leads.csv"
    app.press("Start batch (3")
    wait(sheet.exists, "the first suburb's leads", 90)
    free = lock(sheet)                         # he opens it in Excel while the batch runs
    app.press("Leads")
    picture("09-batch-running")
    app.answer("waiting beside it", 180)
    held = len(rows(sheet))
    free()
    app.press("Drive")
    app.press("Leads")
    time.sleep(2)
    got = rows(sheet)
    picture("10-leads")
    assert held < 6 and len(got) == 6 and not list(LEADS.glob("*waiting*")), (held, got)
    ok(f"a batch keeps going with its spreadsheet open, and all {len(got)} leads are in it after ({held} were before)")


def history_page() -> None:
    app.press("History")
    runs = [p for p in (DATA / "runs").iterdir() if (p / "run.json").exists()]
    app.wait_says(f"{len(runs)} jobs")
    assert sum("Replay" in p.name for p in runs) == 2, [p.name for p in runs]
    app.type_in(app.box("Find a past job"), "flat white buy")
    app.wait_says(f"1 of {len(runs)} jobs")
    picture("11-history")
    assert app.says("You asked: Please buy a flat white"), "the search leaves another job on show"
    app.press("Delete this job")
    time.sleep(1)
    keyboard.send_keys("%y")
    app.wait_says(f"0 of {len(runs) - 1} jobs")
    ok("History finds a job and deletes it")


def settings() -> None:
    app.press("Settings")
    app.press("More")
    picture("12-settings")
    app.press("Drive")
    prompt = app.pop_up("Save your settings?")
    app.press("Save settings", prompt)
    assert config()["max_steps"] == 45, config()["max_steps"]
    ok("Settings asks before you leave with changes, and saves them")


def chrome_closed() -> None:
    pids = our_chrome()
    assert pids, "the app's Chrome wasn't found"
    for pid in pids:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
    app.wait_says("browser was closed", 20)
    picture("13-chrome-closed")
    app.press("Open it again")
    wait(our_chrome, "Chrome to open again", 40)
    time.sleep(3)
    for pid in our_chrome():
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
    app.wait_says("browser was closed", 20)
    app.job("Find the opening hours at http://pretend.cafe")
    app.answer("7 am to 2 pm", 120)
    ok("Chrome being closed is noticed, and the next job opens it again and runs by itself")


def updates() -> None:
    app.press("Check for")
    app.wait_says("newest Local Browser Agent", 30)
    ok("Check for updates answers")


def close_and_reopen() -> None:
    global app, model
    model.shutdown()
    model.server_close()
    app.close()
    time.sleep(3)
    assert not our_chrome(), "Chrome was left running"
    ok("closing the app leaves nothing running")

    app = App(EXE)
    app.wait_says("Couldn't use the other PC's model", 60)
    assert app.says("Couldn't reach 127.0.0.1") and not app.says("Same app, new layout")
    time.sleep(6)
    picture("14-other-pc-off")
    model = serve(reply, MODEL_PORT)
    app.press("Try again")
    app.wait_says("Connected to", 60)
    app.press("Jobs")
    app.wait_says("Your saved jobs (1 of 8)")
    app.wait_says("Your recordings (1)")
    assert config()["max_steps"] == 45
    picture("15-opened-again")
    app.close()
    ok("with the other PC off it says so, Try again works, and everything is still there")


def everything() -> None:
    first_open()
    bad = []
    for part in (typed_early, a_job, asks_first, saved_job, recording, leads, history_page, settings, chrome_closed,
                 updates, close_and_reopen):
        try:
            part()
        except Exception as e:  # noqa: BLE001 - see how the rest does too
            bad.append(part.__name__)
            traceback.print_exc(file=sys.stdout)
            print(f"CHECK FAIL {part.__name__}: {e}", flush=True)
            picture(f"zz-{part.__name__}")
            for name in ("Answer", "The agent needs your OK", "Save your recording", "My recording",
                         "Save your settings?"):
                if not app.no_pop_up(name):
                    app.pop_up(name).close()
    assert not bad, bad


# ---------- the real Fara model ----------

def real() -> None:
    global app
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "config.json").write_text(json.dumps({
        "server_mode": "remote", "server_address": "127.0.0.1", "start_page": SITE_URL, "max_steps": 10,
        "remote_model": os.environ.get("FARA", "hf.co/bartowski/Fara1.5-4B-GGUF:Q4_K_M"),
        "guide_done": ["setup", "type", "run", "watch", "answer", "new-look"]}))
    app = App(EXE)
    started = time.monotonic()
    wait(lambda: app.says("Connected to") or app.says("Needs attention"), "the model", 3000)
    picture("r1-connected")
    print("The window says:", [t for t in app.texts() if t and len(t) > 25][:30], flush=True)
    assert app.says("Connected to"), "the app couldn't use the real model"
    ok(f"the app had Ollama download the real Fara model, set it up and checked it can see "
       f"({(time.monotonic() - started) / 60:.0f} min)")
    for n, (job, right) in enumerate((
            ("What are the cafe's opening hours on this page?", r"7\s*(:00)?\s*(am|a\.m\.)?.*2"),
            ("Type flat white in the cafe's search box, press Search, and tell me what it costs.", r"5|five")), 1):
        before = {p.name for p in (DATA / "runs").glob("*")}
        started, seen = time.monotonic(), 0
        app.job(job)
        while time.monotonic() - started < 3600 and app.no_pop_up("Answer"):
            shots = [p for p in (DATA / "runs").glob("*/screenshot_*_pre.png") if p.parent.name not in before]
            if len(shots) != seen:
                seen = len(shots)
                picture(f"r2-job-{n}-look-{seen}")
            time.sleep(5)
        picture(f"r3-job-{n}-answer")
        run = next(p for p in (DATA / "runs").iterdir() if p.name not in before)
        note = json.loads((run / "run.json").read_text(encoding="utf-8"))
        print("Steps:", note["steps"], "\nAnswer:", note["answer"], "\nTook:", note["took"], flush=True)
        assert note["ok"] and re.search(right, note["answer"], re.I | re.S), "wrong answer"
        ok(f"real Fara, {job!r}: right, in {note['took']}")
        app.press("Close", app.pop_up("Answer"), which=-1)
    app.close()


def main() -> int:
    try:
        real() if "real" in sys.argv[2:] else everything()
    except BaseException as e:  # noqa: BLE001 - show what was on the screen
        print(f"CHECK FAIL {type(e).__name__}: {e}", flush=True)
        picture("zz-when-it-failed")
        log = DATA / "agent.log"
        print("The app's log:\n" + (log.read_text(errors="replace")[-5000:] if log.exists() else "none"), flush=True)
        raise
    print("FULL RUN OK", flush=True)
    return 0


site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
SITE_URL = f"http://localhost:{site.server_port}/"
EXE = sys.argv[1]
if __name__ == "__main__":
    threading.Thread(target=site.serve_forever, daemon=True).start()
    sys.exit(main())
