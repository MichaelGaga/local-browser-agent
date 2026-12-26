"""Leads batch: reading leads out of an answer, one spreadsheet with no repeats, and the
window running one job per suburb without anyone pressing anything."""

import csv
from datetime import date

from PySide6.QtWidgets import QApplication

from lba import batch
from lba.ui import main_window as mw

ANSWER = """I found these businesses with no website:
1. Mat's Mowing and Maintenance | Mermaid Waters | +61 410 208 177
2. **Gold Coast Lawn Mowing** | not shown | +61 423 122 345
- The Lawn mowing men | Nerang | not shown
Name | Suburb | Phone
Jim's Mowing, Varsity Lakes, (07) 5555 1234"""


def test_parse_leads():
    leads = batch.parse_leads(ANSWER, "Robina")
    assert [(x.name, x.suburb, x.phone) for x in leads] == [
        ("Mat's Mowing and Maintenance", "Mermaid Waters", "0410 208 177"),
        ("Gold Coast Lawn Mowing", "Robina", "0423 122 345"),
        ("The Lawn mowing men", "Nerang", ""),
        ("Jim's Mowing", "Robina", "(07) 5555 1234"),
    ]
    assert batch.parse_leads("Ran out of steps (40) before finishing, and it couldn't sum up.", "X") == []


def test_sheet_never_lists_twice(tmp_path):
    sheet = batch.LeadsSheet("lawn mowing", tmp_path)
    new = sheet.add(batch.parse_leads(ANSWER, "Robina"), "lawn mowing", "Robina", date(2026, 12, 18))
    assert len(new) == 4
    # The same numbers written another way, in a later batch: nothing new.
    again = batch.LeadsSheet("lawn mowing", tmp_path)
    assert again.add([batch.Lead("Mats Mowing", "X", "0410208177"),
                      batch.Lead("The Lawn Mowing Men", "Y", "")], "lawn mowing", "Nerang") == []
    rows = list(csv.DictReader(open(sheet.path, encoding="utf-8-sig")))
    assert len(rows) == 4 and rows[0]["Found on"] == "18-Dec-2026" and rows[0]["Searched in"] == "Robina"


def test_two_failures_stop_the_batch(tmp_path):
    b = batch.Batch("plumbers", ["Robina", "Nerang", "Miami"], sheet=batch.LeadsSheet("plumbers", tmp_path))
    assert "maps/search/plumbers+in+Robina" in b.job_text()
    b.record("", ok=False)
    assert not b.finished() and b.current == "Nerang"
    b.record("", ok=False)
    assert b.finished() and "Two jobs in a row failed" in b.summary()


def test_batch_in_window(monkeypatch, tmp_path):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    monkeypatch.setattr(mw.Config, "save", lambda self: None)            # leave the guide as it was
    w = mw.MainWindow()
    w._on_server_ready(7.0)
    monkeypatch.setattr(mw.QTimer, "singleShot", lambda ms, fn: fn())    # no waiting between suburbs
    ran = []

    def fake_run():
        ran.append(w.job.toPlainText())
        w.set_state("working", "Working")
    monkeypatch.setattr(w, "run_job", fake_run)
    shown = []
    monkeypatch.setattr(w, "show_answer", lambda: shown.append(w.answer_text))

    # The Leads page: every suburb in view and ticked, pick two, type a trade, start.
    page = w.leads
    assert len(page.places) == len(mw.quick_jobs.SUBURBS) - 1 and page.go.isEnabled()
    page.tick_all(False)
    assert not page.go.isEnabled()
    page.places["Robina"].setChecked(True)
    page.places["Nerang"].setChecked(True)
    assert page.go.text() == "Start batch (2 suburbs)" and page.go.isEnabled()
    page.trade.setCurrentText("lawn mowing")
    page.go.click()
    assert w.page == "drive" and not page.go.isEnabled() and not page.now.isHidden()
    w.batch.sheet = batch.LeadsSheet("lawn mowing", tmp_path)
    assert "lawn+mowing+in+Nerang" in ran[-1] and len(ran) == 1
    w._on_job_done("Mat's Mowing and Maintenance | Mermaid Waters | +61 410 208 177", None)
    assert "lawn+mowing+in+Robina" in ran[-1] and not shown      # straight on to the next suburb
    w._on_job_done("Gold Coast Lawn Mowing | Robina | +61 423 122 345\n"
                   "Mat's Mowing and Maintenance | Mermaid Waters | 0410 208 177", None)
    assert w.batch is None and len(shown) == 1
    assert shown[0].startswith("Batch done: lawn mowing in 2 suburbs. 2 new leads")
    assert w.run_dir == tmp_path and w.state == "ready"
    assert page.now.isHidden() and page.go.isEnabled()
    trade, count, _, path = batch.saved_sheets(tmp_path)[0]
    assert (trade, count) == ("lawn mowing", 2) and path.name == "lawn mowing leads.csv"
    w.close()


def test_leads_wait_while_the_spreadsheet_is_open_in_excel(tmp_path, monkeypatch):
    sheet = batch.LeadsSheet("plumbers", tmp_path)
    sheet.add([batch.Lead("First", "Robina", "0400 000 001")], "plumbers", "Robina")
    real = open

    def locked(path, mode="r", *a, **kw):
        if str(path) == str(sheet.path) and "a" in mode:
            raise PermissionError(13, "open in Excel")
        return real(path, mode, *a, **kw)
    monkeypatch.setattr(batch, "open", locked, raising=False)
    assert len(sheet.add([batch.Lead("Second", "Nerang", "0400 000 002")], "plumbers", "Nerang")) == 1
    assert len(sheet.add([batch.Lead("Third", "Miami", "0400 000 003")], "plumbers", "Miami")) == 1
    assert "2 leads are waiting" in sheet.note and len(batch.read_rows(sheet.path)) == 1
    b = batch.Batch("plumbers", ["Robina"], sheet=sheet)
    assert "2 leads are waiting" in b.summary()
    # A new batch knows about the waiting ones too, and nothing is lost or doubled once Excel closes.
    assert batch.LeadsSheet("plumbers", tmp_path).add([batch.Lead("2nd", "X", "0400000002")], "plumbers", "X") == []
    monkeypatch.undo()
    batch.add_waiting(tmp_path)
    assert sheet.note == "" and not sheet.waiting_path.exists()
    sheet.add([batch.Lead("Fourth", "Tugun", "0400 000 004")], "plumbers", "Tugun")
    assert [r[0] for r in batch.read_rows(sheet.path)] == ["First", "Second", "Third", "Fourth"]
    assert [s[0] for s in batch.saved_sheets(tmp_path)] == ["plumbers"]


def test_a_sheet_saved_by_excel_in_windows_letters_still_reads(tmp_path):
    (tmp_path / "cafes leads.csv").write_bytes(
        "Business,Suburb,Phone,Trade,Searched in,Found on\r\nCafé Ōne,Robina,0400 000 001,cafes,Robina,1\r\n"
        .replace("Ō", "O").encode("cp1252"))
    sheet = batch.LeadsSheet("cafes", tmp_path)
    assert sheet.add([batch.Lead("Cafe One", "", "0400 000 001")], "cafes", "Robina") == []
    assert batch.saved_sheets(tmp_path)[0][1] == 1


def test_stop_after_a_failure_does_not_blame_the_model_pc(tmp_path):
    b = batch.Batch("plumbers", ["Robina", "Nerang", "Miami"], sheet=batch.LeadsSheet("plumbers", tmp_path))
    b.record("", ok=False)
    b.stopped = True                           # he pressed Stop during the second one
    b.record("", ok=False)
    assert b.finished() and "Two jobs" not in b.summary()
