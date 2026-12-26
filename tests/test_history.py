"""Past jobs: kept when a job ends, read back with their pictures, and old folders still show."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime

from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

from lba import history
from lba.dates import read_stamp, stamp
from lba.ui import history_page
from lba.ui import main_window as mw


def _pic(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (144, 90), "blue").save(path)
    return path


def _make(root):
    """A new folder, an old one from before run.json, and an old replay."""
    new = root / "24-Dec-2026 9.05pm - Find the forecast"
    pic = _pic(new / "screenshot_1_pre.png")
    history.save(new, title="Find the forecast", job="Find the forecast", answer="\n- **Sunny**, 29",
                 ok=True, took="42 sec", steps=[("Step 1: Open bom.gov.au", str(pic)), ("Step 2: Done", None)])
    old = root / "17-Dec-2026 8.55am - Go to example"
    for n in (1, 2, 10):
        _pic(old / f"screenshot_{n}_pre.png")
    (old / "job.txt").write_text("Go to example.com", encoding="utf-8")
    replay = root / "18-Dec-2026 1.00pm - Replay Coomera plumbers"
    _pic(replay / "run_1" / "step_1.png")
    _pic(replay / "run_2" / "step_1.png")
    (replay / "answer.txt").write_text("Replayed 2 times", encoding="utf-8")


def test_save_and_read_back(tmp_path):
    assert read_stamp(stamp(datetime(2026, 12, 7, 0, 5))) == datetime(2026, 12, 7, 0, 5)
    assert read_stamp("notes") is None
    _make(tmp_path)
    new, replay, old = history.load_all(tmp_path)                # newest first
    assert (new.title, new.ok, new.took, new.first_line) == ("Find the forecast", True, "42 sec", "Sunny, 29")
    assert new.steps[0][1].endswith("screenshot_1_pre.png") and new.steps[1][1] is None
    assert '"screenshot_1_pre.png"' in (new.folder / "run.json").read_text()   # still works if the folder moves
    assert old.job == "Go to example.com" and not old.ok
    assert [c for c, _ in old.steps] == ["Step 1", "Step 2", "Step 10"]
    assert replay.recording == "Coomera plumbers" and [c for c, _ in replay.steps] == ["Run 1, step 1", "Run 2, step 1"]


def test_history_page(monkeypatch, tmp_path):
    QApplication.instance() or QApplication([])
    _make(tmp_path)
    monkeypatch.setattr(history, "runs_dir", lambda: tmp_path)
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    monkeypatch.setattr(mw.Config, "save", lambda self: None)
    w = mw.MainWindow()
    w.show()
    w._on_server_ready(7.0)
    w.go("history")
    page = w.history
    assert page.list.count() == 3 and "Sunny" in page.panel.text.toPlainText()
    assert "24-Dec-2026" in page.panel.chip.text() and page.panel.strip.count() == 1
    page.find.setText("example")
    assert [page.list.item(i).isHidden() for i in range(3)] == [True, True, False]
    assert page.list.currentRow() == 2                           # so Delete is about the one you can see
    page.find.setText("nothing like this")
    assert page.current() is None and page.right.currentIndex() == 0
    page.find.clear()
    page.list.setCurrentRow(0)

    ran = []
    monkeypatch.setattr(w, "run_job", lambda: ran.append(w.job.toPlainText()))
    page.again_btn.click()
    assert ran == ["Find the forecast"] and w.page == "drive"
    w.go("history")
    page.list.setCurrentRow(1)                                   # a replay whose recording is gone
    assert not page.again_btn.isEnabled()
    monkeypatch.setattr(history_page.QMessageBox, "question", lambda *a: QMessageBox.Yes)
    page.delete_btn.click()
    assert page.list.count() == 2 and not (tmp_path / "18-Dec-2026 1.00pm - Replay Coomera plumbers").exists()

    # A job that ends is on the page next time you open it.
    folder = tmp_path / "25-Dec-2026 8.00am - New one"
    w.job_text = "New one"
    w._step_pics = []
    w._finish("All done", folder, ok=True)
    w.answer_window.close()
    w.go("drive")
    w.go("history")
    assert page.list.item(0).data(history_page.RUN).title == "New one"
    w.close()
