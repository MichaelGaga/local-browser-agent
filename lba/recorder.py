"""Teach by showing: record a job you do yourself in the left pane, then replay it fast.

Recording notes each click, typing, key and scroll by WHICH thing you used (its label, text,
id, place in the page), not by where it was on the screen. Words you typed can be turned into
fill-ins ({{area}}), so one recording runs for any suburb. Replay does the steps straight
with Playwright: no model, no graphics card. If a step can't find its button any more (the
site changed), `repair` is asked to do that one step (the app hands it to Fara), and the
recording takes the new button from what was done.
"""

import asyncio
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import quote_plus

from .paths import data_dir
from .quick_jobs import SUBURBS, TRADES

# Put into every page (main frame only). Sends what you do to Python through window.__lbaRec.
RECORD_JS = r"""
(() => {
  if (window.top !== window || window.__lbaRecOn) return;
  window.__lbaRecOn = true;
  const send = (o) => { try { window.__lbaRec && window.__lbaRec(o); } catch (e) {} };
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const ACT = 'a,button,input,select,textarea,label,summary,[role=button],[role=link],[role=option],' +
              '[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=combobox],[role=searchbox],' +
              '[onclick],[jsaction],[tabindex]';
  function cssPath(el) {
    const parts = [];
    while (el && el.nodeType === 1 && el !== document.body && parts.length < 8) {
      if (el.id && !/\d{3,}/.test(el.id)) { parts.unshift('#' + CSS.escape(el.id)); break; }
      let i = 1, s = el;
      while ((s = s.previousElementSibling)) if (s.tagName === el.tagName) i++;
      parts.unshift(el.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
      el = el.parentElement;
    }
    return parts.join(' > ');
  }
  function describe(el) {
    const d = {tag: el.tagName.toLowerCase(), css: cssPath(el)};
    if (el.id && !/\d{3,}/.test(el.id)) d.id = el.id;
    const label = el.getAttribute('aria-label'); if (label) d.label = clean(label).slice(0, 100);
    if (el.getAttribute('name')) d.name = el.getAttribute('name');
    if (el.getAttribute('placeholder')) d.placeholder = el.getAttribute('placeholder');
    if (el.getAttribute('role')) d.role = el.getAttribute('role');
    if (!/^(input|textarea|select)$/.test(d.tag)) {
      const t = clean(el.innerText); if (t && t.length <= 80) d.text = t;
    }
    const r = el.getBoundingClientRect();
    d.x = (r.left + r.width / 2) / innerWidth; d.y = (r.top + r.height / 2) / innerHeight;
    return d;
  }
  const actionable = (el) => (el && el.closest && el.closest(ACT)) || el;
  const secret = (el) => el && el.tagName === 'INPUT' && (el.type === 'password' ||
      /password|one-time-code|cc-/.test(el.getAttribute('autocomplete') || ''));
  const typable = (el) => el && (/^(INPUT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable);
  addEventListener('click', (e) => {
    if (!e.isTrusted) return;
    const el = actionable(e.target); if (el && el.nodeType === 1) send({kind: 'click', target: describe(el)});
  }, true);
  addEventListener('input', (e) => {
    const el = e.target; if (!typable(el)) return;
    if (secret(el)) { send({kind: 'secret'}); return; }        // never what was typed
    send({kind: 'type', target: describe(el), value: el.isContentEditable ? el.innerText : el.value});
  }, true);
  addEventListener('change', (e) => {
    const el = e.target;
    if (el && el.tagName === 'SELECT') {
      const o = el.options[el.selectedIndex];
      send({kind: 'type', target: describe(el), value: o ? clean(o.text) : el.value});
    }
  }, true);
  addEventListener('keydown', (e) => {
    if (!e.isTrusted || !/^(Enter|Tab|Escape)$/.test(e.key)) return;
    send({kind: 'key', target: describe(actionable(e.target) || document.body), value: e.key});
  }, true);
  let wheelBox = null, wheelSum = 0, wheelTimer = null;
  function scroller(el) {
    while (el && el !== document.body && el.nodeType === 1) {
      const s = getComputedStyle(el);
      if (/(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 4) return el;
      el = el.parentElement;
    }
    return document.scrollingElement || document.body;
  }
  addEventListener('wheel', (e) => {
    if (!e.isTrusted) return;
    const box = scroller(e.target);
    if (wheelBox && wheelBox !== box) flush();
    wheelBox = box; wheelSum += e.deltaY;
    clearTimeout(wheelTimer); wheelTimer = setTimeout(flush, 700);
  }, true);
  function flush() {
    if (wheelBox && Math.abs(wheelSum) > 20) send({kind: 'scroll', target: describe(wheelBox), value: String(Math.round(wheelSum))});
    wheelBox = null; wheelSum = 0;
  }
  send({kind: 'loaded', value: location.href});
})();
"""

KINDS = ("open", "back", "click", "type", "key", "scroll")
LOAD_GAP = 6.0      # a page load this long after the last thing you did came from the address bar


@dataclass
class Act:
    kind: str
    target: dict = field(default_factory=dict)
    value: str = ""

    def thing(self, answers: Optional[dict] = None) -> str:
        t = {k: fill(v, answers) if isinstance(v, str) else v for k, v in self.target.items()}
        for key in ("label", "text", "placeholder"):
            if t.get(key):
                return f"“{t[key][:60]}”"
        if t.get("role") in ("combobox", "searchbox"):
            return "the search box"
        return {"input": "the box", "textarea": "the box", "a": "the link", "button": "the button",
                "select": "the list"}.get(t.get("tag", ""), "the page")

    def words(self, answers: Optional[dict] = None) -> str:
        v = fill(self.value, answers)
        if self.kind == "open":
            return f"Open {v}"
        if self.kind == "back":
            return "Go back"
        if self.kind == "click":
            return f"Click {self.thing(answers)}"
        if self.kind == "type":
            return f"Type “{v}” in {self.thing(answers)}"
        if self.kind == "key":
            return f"Press {v}"
        if self.kind == "scroll":
            return f"Scroll {'down' if int(float(v or 0)) > 0 else 'up'} in {self.thing(answers)}"
        return self.kind


@dataclass
class FillIn:
    name: str           # key used in {{name}}
    question: str       # what the fill-in dialog asks
    default: str        # what you typed when recording
    choices: tuple = ()


@dataclass
class Recording:
    title: str = "My recording"
    acts: list = field(default_factory=list)
    blanks: list = field(default_factory=list)
    question: str = ""   # asked of the last page after the replay (one model call), optional

    # ---- saving ----

    def to_json(self) -> str:
        return json.dumps({"title": self.title, "question": self.question,
                           "acts": [asdict(a) for a in self.acts],
                           "blanks": [asdict(b) | {"choices": list(b.choices)} for b in self.blanks]}, indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Recording":
        d = json.loads(text)
        return cls(d.get("title", "My recording"), [Act(**a) for a in d.get("acts", [])],
                   [FillIn(b["name"], b["question"], b["default"], tuple(b.get("choices", ())))
                    for b in d.get("blanks", [])], d.get("question", ""))

    def save(self, folder: Optional[Path] = None) -> Path:
        folder = folder or recordings_dir()
        path = folder / f"{safe_name(self.title)}.json"
        path.write_text(self.to_json(), encoding="utf-8")
        return path

    # ---- fill-ins ----

    def make_blank(self, phrase: str, name: str, question: str, choices: tuple = ()) -> bool:
        """Turn every place `phrase` was typed (and where it shows in a web address or on a
        button you clicked) into {{name}}. False if the phrase isn't there."""
        if not phrase or any(b.name == name for b in self.blanks):
            return False
        hit = False
        url_form = quote_plus(phrase)
        for a in self.acts:
            if a.kind == "open":
                for form, mark in ((phrase, "{{%s}}" % name), (url_form, "{{%s|url}}" % name),
                                   (phrase.replace(" ", "%20"), "{{%s|url20}}" % name)):
                    if form in a.value:
                        a.value, hit = a.value.replace(form, mark), True
            elif a.kind == "type" and phrase in a.value:
                a.value, hit = a.value.replace(phrase, "{{%s}}" % name), True
            for key in ("label", "text"):
                if phrase in a.target.get(key, ""):
                    a.target[key] = a.target[key].replace(phrase, "{{%s}}" % name)
        if hit:
            self.blanks.append(FillIn(name, question, phrase, tuple(choices)))
        return hit

    def drop_blank(self, name: str) -> None:
        b = next((x for x in self.blanks if x.name == name), None)
        if b is None:
            return
        self.blanks.remove(b)
        back = {name: b.default}
        for a in self.acts:
            a.value = fill(a.value, back)
            for key in ("label", "text"):
                if key in a.target:
                    a.target[key] = fill(a.target[key], back)

    def defaults(self) -> dict:
        return {b.name: b.default for b in self.blanks}


# ---------- after recording: which typed words can become fill-ins ----------

SMALL = {"in", "the", "a", "an", "near", "and", "of", "for", "to", "at", "on", "me", "my", "with", "or"}
MAPS_QUESTION = ("Which businesses in the results have no Website link? Give each one's name and phone "
                 "number exactly as written, and its suburb if shown. Write one line for each business, "
                 "as: name | suburb | phone.")


def typed_phrases(acts: list) -> list:
    """The words you typed, as tappable bits. Known trades and suburbs stay whole
    ("Surfers Paradise", "pest control"); little words like "in" are left out."""
    known = sorted({k.lower() for k in TRADES + SUBURBS}, key=len, reverse=True)
    out = []
    for a in acts:
        if a.kind != "type" or not a.value:
            continue
        words = [w for w in re.split(r"\s+", re.sub(r"\{\{[^}]*\}\}", " ", a.value)) if w]
        i = 0
        while i < len(words):
            for k in known:
                n = len(k.split())
                if " ".join(words[i:i + n]).lower().strip(",.") == k:
                    phrase = " ".join(words[i:i + n]).strip(",.")
                    break
            else:
                n, phrase = 1, words[i].strip(",.!?")
            if phrase and phrase.lower() not in SMALL and phrase not in out:
                out.append(phrase)
            i += n
    return out


def guess_blank(phrase: str, taken: set) -> tuple:
    """(name, question, choices) for a word you tapped."""
    low = phrase.lower()
    if low in {t.lower() for t in TRADES} and "business" not in taken:
        return "business", "What kind of business?", TRADES
    if low in {s.lower() for s in SUBURBS} and "area" not in taken:
        return "area", "Which suburb?", SUBURBS
    n = 1
    while f"word{n}" in taken:
        n += 1
    return f"word{n}", f"Instead of “{phrase}”", ()


def is_maps(acts: list) -> bool:
    return any(a.kind == "open" and "google." in a.value and "/maps" in a.value for a in acts)


def fill(text: str, answers: Optional[dict]) -> str:
    if not answers or "{{" not in (text or ""):
        return text
    for name, value in answers.items():
        text = (text.replace("{{%s|url}}" % name, quote_plus(value))
                .replace("{{%s|url20}}" % name, value.replace(" ", "%20"))
                .replace("{{%s}}" % name, value))
    return text


def safe_name(title: str) -> str:
    return re.sub(r"[^\w\- ]", "", title).strip()[:60] or "recording"


def recordings_dir() -> Path:
    p = data_dir() / "recordings"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_all(folder: Optional[Path] = None) -> list:
    out = []
    for p in sorted((folder or recordings_dir()).glob("*.json")):
        try:
            out.append(Recording.from_json(p.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def free_name(title: str, folder: Optional[Path] = None) -> str:
    """The title, or "title 2" and so on when there's a recording by that name already."""
    n, name = 1, title
    while ((folder or recordings_dir()) / f"{safe_name(name)}.json").exists():
        n += 1
        name = f"{title} {n}"
    return name


def delete(title: str, folder: Optional[Path] = None) -> None:
    p = (folder or recordings_dir()) / f"{safe_name(title)}.json"
    p.unlink(missing_ok=True)


def runs_for(answers: dict) -> list:
    """A fill-in answered "Coomera, Nerang, Robina" means three runs. Two lists: every mix."""
    runs = [{}]
    for name, value in answers.items():
        options = [v.strip() for v in str(value).split(",") if v.strip()] or [""]
        runs = [dict(r, **{name: o}) for r in runs for o in options]
    return runs


# ---------- recording ----------

def add_event(acts: list, ev: dict) -> None:
    """Add one thing you did, merging typing into one step and a run of scrolls into one."""
    kind = ev.get("kind")
    if kind not in KINDS:
        return
    act = Act(kind, dict(ev.get("target") or {}), str(ev.get("value", "")))
    last = acts[-1] if acts else None
    same = last is not None and last.target.get("css") == act.target.get("css") and last.kind == kind
    if kind == "type" and last is not None and last.kind == "type" and same_box(last.target, act.target):
        last.value, last.target = act.value, act.target   # still typing (sites can swap the box's id)
        return
    if kind == "scroll" and same:
        last.value = str(int(float(last.value or 0)) + int(float(act.value or 0)))
        return
    if kind == "click" and last is not None and last.kind == "click" and same and \
            time.monotonic() - getattr(last, "_at", 0) < 0.4:
        return                                   # a double-click is one step
    act._at = time.monotonic()
    acts.append(act)


def real_page(url: str) -> bool:
    return url.startswith(("http://", "https://", "file:"))


def same_box(a: dict, b: dict) -> bool:
    if a.get("css") and a.get("css") == b.get("css"):
        return True
    return a.get("tag") == b.get("tag") and any(a.get(k) and a.get(k) == b.get(k)
                                                  for k in ("role", "name", "placeholder", "label"))


class Recorder:
    """Lives on the browser's thread. One per browser."""

    def __init__(self):
        self.acts: list = []
        self.on = False
        self.on_event: Callable[[Act], None] = lambda a: None
        self.on_secret: Callable[[], None] = lambda: None      # a password or card number was typed, and left out
        self._installed = False
        self._last = 0.0

    async def install(self, env) -> None:
        if self._installed:
            return
        context = env._context
        await context.expose_binding("__lbaRec", lambda _src, ev: self._event(ev))
        await context.add_init_script(RECORD_JS)
        for page in context.pages:
            try:
                await page.evaluate(RECORD_JS)
            except Exception:
                pass
        self._installed = True

    def _event(self, ev) -> None:
        if not (self.on and isinstance(ev, dict)):
            return
        now = time.monotonic()
        if ev.get("kind") == "secret":
            self._last = now
            self.on_secret()
            return
        if ev.get("kind") == "loaded":
            # A new page loaded with nothing done just before it: he typed an address into
            # Chrome's own bar (which the page can't see). Note it as an Open step.
            url = str(ev.get("value", ""))
            opened = [a.value for a in self.acts if a.kind == "open"]
            if real_page(url) and now - self._last > LOAD_GAP and (not opened or opened[-1] != url):
                add_event(self.acts, {"kind": "open", "value": url})
                self.on_event(self.acts[-1])
            return
        self._last = now
        n = len(self.acts)
        add_event(self.acts, ev)
        if self.acts and (len(self.acts) != n or ev.get("kind") in ("type", "scroll")):
            self.on_event(self.acts[-1])

    async def start(self, env) -> None:
        await self.install(env)
        page = env._page
        self.acts = [Act("open", value=page.url)] if real_page(page.url) else []
        self._last = time.monotonic()
        self.on = True
        if self.acts:
            self.on_event(self.acts[0])        # so the page you started on shows in the steps too

    def note(self, kind: str, value: str = "") -> None:
        """Things done from the app's own bar (an address, Back), which the page can't see."""
        if self.on:
            self._last = time.monotonic()
            add_event(self.acts, {"kind": kind, "value": value})
            self.on_event(self.acts[-1])

    def stop(self) -> list:
        self.on = False
        acts, self.acts = self.acts, []
        return acts


# ---------- replay ----------

class StepFailed(Exception):
    pass


def candidates(page, t: dict, answers: Optional[dict]) -> list:
    """Ways to find the thing a step used, most exact first."""
    t = {k: fill(v, answers) if isinstance(v, str) else v for k, v in t.items()}
    tag = t.get("tag") or "*"
    out = []
    if t.get("id"):
        out.append(page.locator(f"[id={json.dumps(t['id'])}]"))
    if t.get("label"):
        out.append(page.locator(f"{tag}[aria-label={json.dumps(t['label'])}]"))
        out.append(page.get_by_label(t["label"], exact=True))
    if t.get("name"):
        out.append(page.locator(f"{tag}[name={json.dumps(t['name'])}]"))
    if t.get("placeholder"):
        out.append(page.get_by_placeholder(t["placeholder"], exact=True))
    if t.get("text"):
        exact = re.compile(r"^\s*" + re.escape(t["text"]) + r"\s*$")
        if t.get("role"):
            out.append(page.get_by_role(t["role"], name=t["text"], exact=True))
        out.append(page.locator(tag).filter(has_text=exact))
    if t.get("css"):
        out.append(page.locator(t["css"]))
    return out


async def find(page, t: dict, answers: Optional[dict] = None, wait: float = 10.0):
    end = time.monotonic() + wait
    while True:
        for loc in candidates(page, t, answers):
            try:
                n = await loc.count()
                for i in range(min(n, 5)):
                    one = loc.nth(i)
                    if await one.is_visible():
                        return one
            except Exception:
                continue
        if time.monotonic() >= end:
            raise StepFailed(f"Couldn't find {Act('click', t).thing(answers)} on the page")
        await asyncio.sleep(0.4)


async def do(env, act: Act, answers: Optional[dict] = None, wait: float = 10.0) -> None:
    page = env._page
    v = fill(act.value, answers)
    if act.kind == "open":
        await page.goto(v, wait_until="domcontentloaded")
    elif act.kind == "back":
        await page.go_back(wait_until="domcontentloaded")
    elif act.kind == "click":
        el = await find(page, act.target, answers, wait)
        await el.click(timeout=8000)
    elif act.kind == "type":
        el = await find(page, act.target, answers, wait)
        if act.target.get("tag") == "select":
            await el.select_option(label=v)
        else:
            await el.fill(v)
    elif act.kind == "key":
        await page.keyboard.press(v)
    elif act.kind == "scroll":
        try:
            box = await (await find(page, act.target, answers, min(wait, 3))).bounding_box()
        except StepFailed:
            box = None
        vp = page.viewport_size or {"width": 1440, "height": 900}
        x = box["x"] + box["width"] / 2 if box else vp["width"] / 2
        y = box["y"] + min(box["height"] / 2, 300) if box else vp["height"] / 2
        await page.mouse.move(x, y)
        left = int(float(v or 0))
        while abs(left) > 0:
            part = max(-500, min(500, left))
            await page.mouse.wheel(0, part)
            left -= part
            await asyncio.sleep(0.35)
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=5000)
    except Exception:
        pass
    await asyncio.sleep(0.6)


Repair = Callable[[Act, dict], Awaitable[Optional[dict]]]


async def replay(env, rec: Recording, answers: dict, *,
                 on_step: Callable[[int, Act, Optional[Path]], None] = lambda i, a, p: None,
                 repair: Optional[Repair] = None, shots: Optional[Path] = None,
                 wait: float = 10.0) -> list:
    """Runs the recording once. Returns the numbers of the steps that were repaired."""
    fixed = []
    for i, act in enumerate(rec.acts, 1):
        try:
            await do(env, act, answers, wait)
        except StepFailed:
            if repair is None:
                raise
            new = await repair(act, answers)
            if not new:
                raise
            act.target = generalise(new, answers)
            fixed.append(i)
        pic = None
        if shots is not None:
            pic = shots / f"step_{i}.png"
            try:
                await env._page.screenshot(path=str(pic))
            except Exception:
                pic = None
        on_step(i, act, pic)
    return fixed


def generalise(target: dict, answers: dict) -> dict:
    """A repaired button may show this run's suburb; put the fill-in back so other runs work."""
    out = dict(target)
    for name, value in (answers or {}).items():
        if not value:
            continue
        for key in ("label", "text"):
            if value in out.get(key, ""):
                out[key] = out[key].replace(value, "{{%s}}" % name)
    return out


async def capture_one(rec: "Recorder", kind: str, do_it: Callable[[], Awaitable[None]]) -> Optional[dict]:
    """Watches while someone else (Fara) does one step; gives back the thing it used for it
    (the last click if the step was a click, and so on)."""
    saved, was_on, tell = rec.acts, rec.on, rec.on_event
    rec.acts, rec.on, rec.on_event = [], True, lambda act: None       # these aren't your steps
    try:
        await do_it()
        await asyncio.sleep(0.8)          # the page's last events (a scroll ends after 0.7 s)
        same = [a for a in rec.acts if a.kind == kind and a.target]
        return same[-1].target if same else None
    finally:
        rec.acts, rec.on, rec.on_event = saved, was_on, tell
