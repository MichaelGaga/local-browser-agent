"""Quick jobs: the built-in ones fill their blanks right, saved jobs come and go, and a chip runs."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from lba import quick_jobs as qj
from lba.ui import main_window as mw


def test_fill_blanks():
    leads = qj.BUILT_IN[0]
    assert leads.title == "Gold Coast leads" and leads.ready()
    assert "search/plumbers+in+Gold+Coast" in leads.fill({})
    text = leads.fill({"business": "electricians"})
    assert "maps/search/electricians+in+Gold+Coast" in text and "fewer than 5" in text and "{" not in text
    assert "+in+Upper+Coomera " in leads.fill({"business": "cafes", "area": " Upper Coomera ", "count": ""})
    for job in qj.BUILT_IN:
        filled = job.fill({b.name: "X" for b in job.blanks})
        assert "{" not in filled and "}" not in filled, job.title
        assert {m[0] for m in qj.BLANK.findall(job.text)} == {b.name for b in job.blanks}, job.title
    odds = qj.BUILT_IN[2]
    assert "don't place a bet" in odds.text and "don't sign in" in odds.text


def test_saved_list():
    saved = []
    assert qj.add_saved(saved, "  ")[0] is False
    ok, _ = qj.add_saved(saved, "Go to bom.gov.au and tell me tomorrow's Gold Coast forecast")
    assert ok and saved[0]["title"].endswith("…") and len(saved[0]["title"]) <= 27
    assert qj.add_saved(saved, saved[0]["text"])[0] is False
    for i in range(qj.MAX_SAVED - 1):
        assert qj.add_saved(saved, f"job {i}")[0]
    ok, msg = qj.add_saved(saved, "one too many")
    assert not ok and "Right-click" in msg


def test_chips_in_window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    w = mw.MainWindow()
    w.cfg.saved_jobs = []
    w._build_quick_jobs()
    assert [c.text() for c in w.quick_chips] == [j.title for j in qj.BUILT_IN] + ["Leads batch"]
    ran = []
    monkeypatch.setattr(w, "run_job", lambda: ran.append(w.job.toPlainText()))

    # Not ready yet: the job goes in the box and waits.
    w.use_quick_job(qj.QuickJob("No blanks", "Open example.com", "tip"))
    assert w.job.toPlainText() == "Open example.com" and not ran
    w._on_server_ready(7.0)
    app.processEvents()

    # A job with blanks asks first, then runs the filled-in text.
    def fake_exec(dlg):
        assert dlg.boxes["area"].text() == "Gold Coast" and dlg.boxes["business"].text() == "plumbers"
        dlg.boxes["business"].setText("")
        assert not dlg.go.isEnabled()            # every blank needs an answer
        dlg.boxes["business"].setText("electricians")
        assert dlg.go.isEnabled()
        return QDialog.Accepted
    monkeypatch.setattr(mw.FillDialog, "exec", fake_exec)
    w.use_quick_job(qj.BUILT_IN[0])
    assert ran and "electricians+in+Gold+Coast" in ran[-1] and "no Website link" in ran[-1]

    # Cancel runs nothing.
    monkeypatch.setattr(mw.FillDialog, "exec", lambda dlg: QDialog.Rejected)
    w.use_quick_job(qj.BUILT_IN[3])
    assert len(ran) == 1

    # Save the job in the box, run it from its chip, then delete it.
    w.job.setPlainText("Check my Gmail for new leads")
    w.save_current_job()
    assert w.cfg.saved_jobs[-1]["text"] == "Check my Gmail for new leads"
    assert w.quick_chips[-1].text() == "\u2605 Check my Gmail for new…"
    w.job.clear()
    w.quick_chips[-1].click()
    assert ran[-1] == "Check my Gmail for new leads"
    w.delete_saved_job("Check my Gmail for new leads")
    assert len(w.quick_chips) == len(qj.BUILT_IN) + 1

    # Chips are off while a job runs.
    w.set_state("working", "Working")
    assert not any(c.isEnabled() for c in w.quick_chips)
    w.close()
