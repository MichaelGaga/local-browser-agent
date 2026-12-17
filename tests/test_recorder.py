"""Teach by showing: what gets written down, fill-ins, saving, replay and the one-step repair."""

import asyncio

from PySide6.QtWidgets import QApplication, QDialog

from lba import recorder as r
from lba.ui import main_window as mw

BOX = {"tag": "input", "id": "searchboxinput", "css": "#searchboxinput"}
FEED = {"tag": "div", "role": "feed", "label": "Results for pest control in Surfers Paradise", "css": "div.f"}


def maps_acts():
    acts = []
    for ev in ({"kind": "open", "value": "https://www.google.com/maps"},
               {"kind": "click", "target": BOX},
               {"kind": "type", "target": BOX, "value": "pest"},
               {"kind": "type", "target": BOX, "value": "pest control in Surfers Paradise"},
               {"kind": "key", "target": BOX, "value": "Enter"},
               {"kind": "scroll", "target": FEED, "value": "600"},
               {"kind": "scroll", "target": FEED, "value": "500"},
               {"kind": "nonsense"}):
        r.add_event(acts, ev)
    return acts


def test_typing_and_scrolls_merge_into_steps():
    acts = maps_acts()
    assert [a.kind for a in acts] == ["open", "click", "type", "key", "scroll"]
    assert acts[2].value == "pest control in Surfers Paradise"
    assert acts[4].value == "1100"
    assert acts[2].words() == "Type “pest control in Surfers Paradise” in the box"
    assert acts[4].words() == "Scroll down in “Results for pest control in Surfers Paradise”"


def test_tapped_words_become_fill_ins_everywhere():
    acts = maps_acts()
    acts[0].value = "https://www.google.com/maps/search/pest+control+in+Surfers+Paradise"
    assert r.typed_phrases(acts) == ["pest control", "Surfers Paradise"]
    rec = r.Recording("Maps leads", acts)
    assert rec.make_blank("pest control", *r.guess_blank("pest control", set())[:2])
    assert rec.make_blank("Surfers Paradise", "area", "Which suburb?")
    assert not rec.make_blank("Brisbane", "word1", "x")                 # not typed: no fill-in
    assert acts[2].value == "{{business}} in {{area}}"
    assert acts[0].value.endswith("/search/{{business|url}}+in+{{area|url}}")
    assert acts[4].target["label"] == "Results for {{business}} in {{area}}"
    run = {"business": "plumbers", "area": "Upper Coomera"}
    assert r.fill(acts[0].value, run).endswith("/search/plumbers+in+Upper+Coomera")
    assert acts[2].words(run) == "Type “plumbers in Upper Coomera” in the box"
    rec.drop_blank("area")                                               # tap again: back as it was
    assert acts[2].value == "{{business}} in Surfers Paradise"
    assert [b.name for b in rec.blanks] == ["business"]


def test_typing_stays_one_step_when_the_box_changes_its_id():
    # Seen on Google Maps: the box had id "ucc-1" for the first letter, then none.
    acts = []
    r.add_event(acts, {"kind": "type", "target": {"tag": "input", "id": "ucc-1", "role": "combobox", "css": "#ucc-1"},
                       "value": "p"})
    r.add_event(acts, {"kind": "type", "target": {"tag": "input", "role": "combobox", "css": "div > input"},
                       "value": "plumbers in Coomera"})
    assert len(acts) == 1 and acts[0].value == "plumbers in Coomera"
    assert acts[0].words() == "Type “plumbers in Coomera” in the search box"
    r.add_event(acts, {"kind": "type", "target": {"tag": "textarea", "css": "t"}, "value": "hi"})
    assert len(acts) == 2


def test_guessing_names_and_runs():
    assert r.guess_blank("Coomera", set())[:2] == ("area", "Which suburb?")
    assert r.guess_blank("plumbers", set())[0] == "business"
    assert r.guess_blank("Coomera", {"area"})[0] == "word1"
    assert r.guess_blank("blue", {"word1"})[0] == "word2"
    assert r.runs_for({"business": "plumbers", "area": "Coomera, Nerang,Robina"}) == [
        {"business": "plumbers", "area": "Coomera"}, {"business": "plumbers", "area": "Nerang"},
        {"business": "plumbers", "area": "Robina"}]


def test_save_load_delete(tmp_path):
    rec = r.Recording("Maps leads!", maps_acts(), question="Which ones?")
    rec.make_blank("Surfers Paradise", "area", "Which suburb?", ("Coomera",))
    path = rec.save(tmp_path)
    assert path.name == "Maps leads.json"
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    back = r.load_all(tmp_path)
    assert len(back) == 1 and back[0].question == "Which ones?"
    assert back[0].blanks[0].choices == ("Coomera",) and back[0].acts[2].value.endswith("{{area}}")
    r.delete("Maps leads!", tmp_path)
    assert r.load_all(tmp_path) == []


# ---------- replay, with a pretend page ----------

class FakeLoc:
    def __init__(self, page, key):
        self.page, self.key = page, key

    async def count(self):
        return 1 if self.key in self.page.there else 0

    def nth(self, _i):
        return self

    def filter(self, has_text):
        return FakeLoc(self.page, self.key + "|" + has_text.pattern)

    async def is_visible(self):
        return True

    async def click(self, timeout=0):
        self.page.done.append(("click", self.key))

    async def fill(self, value):
        self.page.done.append(("fill", self.key, value))

    async def bounding_box(self):
        return {"x": 0, "y": 0, "width": 100, "height": 400}


class FakePage:
    url = "https://www.google.com/maps"
    viewport_size = {"width": 1440, "height": 900}

    def __init__(self, there):
        self.there, self.done = set(there), []
        page = self

        class Kb:
            async def press(self, k):
                page.done.append(("key", k))

        class Mouse:
            async def move(self, x, y):
                pass

            async def wheel(self, dx, dy):
                page.done.append(("wheel", dy))
        self.keyboard, self.mouse = Kb(), Mouse()

    def locator(self, css):
        return FakeLoc(self, css)

    def get_by_label(self, t, exact=True):
        return FakeLoc(self, "label=" + t)

    def get_by_placeholder(self, t, exact=True):
        return FakeLoc(self, "ph=" + t)

    def get_by_role(self, role, name="", exact=True):
        return FakeLoc(self, f"role={role}:{name}")

    async def goto(self, url, wait_until=""):
        self.done.append(("open", url))

    async def wait_for_load_state(self, *a, **k):
        pass

    async def screenshot(self, path):
        pass


class FakeEnv:
    def __init__(self, page):
        self._page = page


def test_replay_runs_steps_and_repairs_one(monkeypatch):
    monkeypatch.setattr(r.asyncio, "sleep", _no_sleep)
    rec = r.Recording("Maps leads", maps_acts())
    rec.make_blank("pest control", "business", "x")
    rec.make_blank("Surfers Paradise", "area", "y")
    # The search box is there by its id; the results list has a new name and can't be found.
    page = FakePage({'[id="searchboxinput"]'})
    asked = []

    async def repair(act, answers):
        asked.append(act.words(answers))
        return {"tag": "button", "text": "Plumbing in Coomera Pty Ltd", "css": "z"}

    seen = []
    fixed = asyncio.run(r.replay(FakeEnv(page), rec, {"business": "plumbers", "area": "Coomera"},
                                 on_step=lambda i, a, p: seen.append(i), repair=repair, wait=0.01))
    assert ("fill", '[id="searchboxinput"]', "plumbers in Coomera") in page.done
    assert ("key", "Enter") in page.done
    # A scroll whose list is missing still scrolls the middle of the page; it never needs a repair.
    assert fixed == [] and seen == [1, 2, 3, 4, 5]
    # Now a click whose button is gone: the agent does it, and the recording learns the new one.
    rec.acts.append(r.Act("click", {"tag": "button", "text": "Plumbing in {{area}} Pty", "css": "x"}))
    fixed = asyncio.run(r.replay(FakeEnv(page), rec, {"business": "plumbers", "area": "Coomera"},
                                 repair=repair, wait=0.01))
    assert fixed == [6] and asked == ["Click “Plumbing in Coomera Pty”"]
    assert rec.acts[5].target["text"] == "Plumbing in {{area}} Pty Ltd"
    # Next time the new button is used straight away. With no way to repair, a missing button
    # stops the replay with a plain reason.
    page.there.add("z")
    rec.acts.append(r.Act("click", {"tag": "a", "text": "Gone", "css": "y"}))
    try:
        asyncio.run(r.replay(FakeEnv(page), rec, {}, wait=0.01))
        raise AssertionError("should have stopped")
    except r.StepFailed as e:
        assert "“Gone”" in str(e)


async def _no_sleep(_s):
    return None


def test_recorder_notes_address_bar_pages(monkeypatch):
    rec = r.Recorder()
    rec.on = True
    rec._last = 0.0
    rec._event({"kind": "loaded", "value": "https://example.com/a"})       # typed in Chrome's bar
    rec._event({"kind": "click", "target": BOX})
    rec._event({"kind": "loaded", "value": "https://example.com/b"})       # came from that click
    assert [a.kind for a in rec.acts] == ["open", "click"]
    rec.on = False
    rec._event({"kind": "click", "target": BOX})
    assert len(rec.acts) == 2


# ---------- the window ----------

def test_record_save_and_replay_in_window(monkeypatch, tmp_path):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    monkeypatch.setattr(mw.Config, "save", lambda self: None)
    monkeypatch.setattr(r, "recordings_dir", lambda: tmp_path)
    w = mw.MainWindow()
    w._on_server_ready(7.0)
    assert not w.record_btn.isEnabled()                 # no browser yet

    # While recording, each step shows up in the list; typing updates its own line.
    w.recording = True
    acts = []
    for ev in ({"kind": "click", "target": BOX}, {"kind": "type", "target": BOX, "value": "pl"},
               {"kind": "type", "target": BOX, "value": "plumbers in Coomera"}):
        n = len(acts)
        r.add_event(acts, ev)
        w._on_recorded(acts[-1] if len(acts) != n or ev["kind"] == "type" else acts[-1])
    assert w.steps.count() == 2 and "plumbers in Coomera" in w.steps.item(1).text()

    def fake_exec(dlg):
        assert dlg.chips["plumbers"].isChecked() and dlg.chips["Coomera"].isChecked()
        assert "Which suburb" in dlg.blank_note.text()
        dlg.chips["Coomera"].setChecked(False)
        dlg.chips["Coomera"].setChecked(True)
        assert sorted(b.name for b in dlg.rec.blanks) == ["area", "business"]
        dlg.name.setText("Coomera plumbers")
        return QDialog.Accepted
    monkeypatch.setattr(mw.RecordingDialog, "exec", fake_exec)
    w._on_recording_done([r.Act("open", value="https://www.google.com/maps")] + acts)
    assert not w.recording and (tmp_path / "Coomera plumbers.json").exists()
    chip = next(c for c in w.quick_chips if c.text().startswith("\u25B6"))

    # Pressing the chip asks for the fill-ins and runs once per suburb.
    started = []
    monkeypatch.setattr(w, "replay", lambda rec, runs: started.append((rec.title, runs)))

    def fill_exec(dlg):
        assert dlg.go.text() == "Replay"
        dlg.boxes["area"].setText("Coomera, Nerang, Robina")
        return QDialog.Accepted
    monkeypatch.setattr(mw.FillDialog, "exec", fill_exec)
    chip.click()
    title, runs = started[0]
    assert title == "Coomera plumbers" and [x["area"] for x in runs] == ["Coomera", "Nerang", "Robina"]
    assert all(x["business"] == "plumbers" for x in runs)
    w.close()
