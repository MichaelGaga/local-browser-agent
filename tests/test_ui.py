"""Opens the real window off-screen and walks it through a job, so the buttons,
guide and step list are checked without a graphics card or a browser."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

from lba.runner import Step
from lba.ui import dialogs, main_window as mw


def _app():
    return QApplication.instance() or QApplication([])


def _pump(app, secs=0.6):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_window_flow(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: {"name": "NVIDIA GeForce RTX 4090", "total_gb": 24.0, "used_gb": 1.2})
    w = mw.MainWindow()
    w.show()
    _pump(app)
    assert w.state == "setup" and not w.run_btn.isEnabled()
    assert w.guide.bubble.isVisible() and "Getting everything ready" in w.guide.bubble.title.text()

    w._on_server_ready(9.6)
    _pump(app)
    assert w.run_btn.isEnabled()
    assert "9.6 GB" in w.gpu.text()
    assert "Type a job" in w.guide.bubble.title.text()

    w.job.setPlainText("Find tomorrow's forecast")
    _pump(app)
    assert "Press Run" in w.guide.bubble.title.text()

    # Pretend a job ran: steps arrive, then the answer.
    shot = tmp_path / "screenshot_1_pre.png"
    Image.new("RGB", (1440, 900), (40, 90, 160)).save(shot)
    w.jobs_started = 1
    w.job_text = w.job.toPlainText()          # what run_job keeps
    w.set_state("working", "Working on your job")
    w._on_step(Step(1, "I should open the weather site.", "Open https://bom.gov.au", {}, shot))
    w._on_step(Step(2, "The forecast is on the page.", "Read the page: tomorrow's forecast", {}, shot))
    _pump(app)
    assert w.steps.count() == 2 and not w.run_btn.isEnabled() and w.stop_btn.isEnabled()
    # While working, the picture pane shows the live feed; a clicked step holds for a moment.
    import io
    buf = io.BytesIO()
    Image.new("RGB", (1440, 900), (200, 30, 30)).save(buf, "JPEG")
    w._on_frame(buf.getvalue())
    assert w.shot.image is not None and w.shot.live
    w._step_clicked(w.steps.item(0))
    assert not w.shot.live and w.shot.image.pixelColor(10, 10).blue() > 120
    w._on_frame(buf.getvalue())
    assert not w.shot.live                     # held: you're looking at a step
    assert "Step 1" in w.driver_bar.text() and w.live_btn.isVisible()
    w._on_step(Step(3, "Still going.", "Scroll 300", {}, shot))
    assert not w.shot.live                     # a new step doesn't pull you away from it
    w.live_btn.click()
    assert w.shot.live and not w.live_btn.isVisible()
    w.steps.takeItem(2)
    w._step_pics.pop()
    assert "Watch it work" in w.guide.bubble.title.text()

    w._job_started = time.monotonic() - 83          # the job took 1 min 23 sec
    w._on_job_done("Tomorrow: sunny, 29 degrees.\n\n- Max 29\n- Rain 0 mm", tmp_path)
    _pump(app)
    assert w.answer_text.startswith("Tomorrow: sunny") and w.answer.text() == "Tomorrow: sunny, 29 degrees."
    # The answer opens in its own window, with the page as it ended plus each step's picture.
    aw = w.answer_window
    assert aw is not None and aw.isVisible() and aw.isWindow()
    assert "Max 29" in aw.text.toPlainText() and "Find tomorrow's forecast" in aw.asked.text()
    assert (tmp_path / "final_page.jpg").exists()
    assert aw.strip.count() == 3 and aw.strip.item(0).text() == "End"
    assert aw.picture.image is not None and aw.picture.image.pixelColor(10, 10).red() > 150
    aw.strip.setCurrentRow(1)
    assert aw.caption.text().startswith("Step 2") and aw.picture.image.pixelColor(10, 10).blue() > 120
    took = w.answer_took.text()
    assert took in ("Took 1 min 23 sec", "Took 1 min 24 sec") and took.lower() in aw.chip.text()
    aw.copy_text()
    assert "Rain 0 mm" in app.clipboard().text()
    aw.close()
    w.show_answer()
    assert aw.isVisible() and w.open_answer_btn.isEnabled()
    aw.close()
    assert w.run_btn.isEnabled()
    assert "Your answer" in w.guide.bubble.title.text()
    # Page zoom, like Ctrl+ in Chrome: buttons, Ctrl+minus in the pane, and back to 100%.
    w.cfg.page_zoom = 1.0
    w.zoom_step(1)
    assert w.cfg.page_zoom == 1.1 and w.zoom_btn.text() == "110%"
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent, Qt
    for _ in range(2):
        w.shot.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Minus, Qt.ControlModifier))
    assert w.cfg.page_zoom == 0.9 and w.zoom_btn.text() == "90%"
    w.zoom_btn.click()
    assert w.cfg.page_zoom == 1.0 and w.zoom_btn.text() == "100%"
    for _ in range(20):
        w.zoom_step(1)
    assert w.cfg.page_zoom == 2.0 and not w.zoom_in_btn.isEnabled()
    w.zoom_step(0)
    w.server.stop()
    w.close()


def test_other_pc_choice_and_settings(monkeypatch):
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(dialogs, "check_address", lambda a: (True, f"Found Ollama 0.40.23 at {a}:11434."))
    w = mw.MainWindow()
    w.show()

    # First-run question: pick "another PC", type the address, Continue.
    d = mw.WhereDialog(w, w.cfg)
    d.show()
    d.there.setChecked(True)
    d.address.edit.setText("10.0.0.20")
    _pump(app, 0.2)
    assert d.address.isVisible()
    d._go()
    assert w.cfg.server_mode == "remote" and w.cfg.server_address == "10.0.0.20"
    assert "Found Ollama" in d.address.result.text()

    # Settings shows the address rows and hides the this-PC rows, and saves nothing until you press Save.
    s = w.settings
    s.load()
    w.go("settings")
    _pump(app, 0.2)
    assert s.isVisible() and s.address.isVisible() and not s.cap.isVisible() and not s.save_btn.isEnabled()
    s.here.click()
    _pump(app, 0.2)
    assert not s.address.isVisible() and s.cap.isVisible() and s.share.isVisible()
    assert s.save_btn.isEnabled() and w.cfg.server_mode == "remote"
    s.undo_btn.click()
    assert s.there.isChecked() and not s.dirty
    used = []
    monkeypatch.setattr(w, "_use_settings", lambda model, browser: used.append((model, browser)))
    s.start_page.setText("https://example.com/")
    s.max_steps.setValue(60)
    s.save_btn.click()
    assert used == [(False, True)] and w.cfg.start_page == "https://example.com/" and w.cfg.max_steps == 60
    s.cap.setValue(10)
    s.save_btn.click()
    assert used[-1] == (True, False) and mw.Config.load().vram_cap_gb == 10
    # Saved while a job runs: it waits for the job to finish.
    w.set_state("working")
    s.share.setChecked(True)
    s.save_btn.click()
    assert len(used) == 2
    w.set_state("ready")
    w._late_settings()
    assert used[-1] == (True, False) and len(used) == 3
    # That PC doesn't answer: nothing is saved.
    monkeypatch.setattr(dialogs, "check_address", lambda a: (False, "Couldn't reach it."))
    s.address.edit.setText("10.0.0.99")
    s.save_btn.click()
    assert w.cfg.server_address == "10.0.0.20" and "Couldn't reach" in s.address.result.text() and s.dirty
    s.undo_btn.click()
    w.go("drive")

    # Connected to the other PC: the top line says where the model is.
    w.server = w._make_server()
    w._on_server_ready(8.9)
    _pump(app, 0.2)
    assert w.run_btn.isEnabled()
    assert "Model on 10.0.0.20" in w.gpu.text() and "8.9 GB" in w.gpu.text()
    assert "Connected to 10.0.0.20" in w.status.text()
    w.close()


def test_window_never_grows_by_itself(monkeypatch):
    """Long step text, long status lines and big pictures used to push the window wider."""
    import io
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    w = mw.MainWindow()
    w.resize(1100, 700)
    w.show()
    _pump(app, 0.3)
    size = (w.width(), w.height())
    w.set_state("working", "Working " + "on a very long status line " * 40)
    buf = io.BytesIO()
    Image.new("RGB", (2880, 1800), (10, 10, 10)).save(buf, "JPEG")
    for n in range(1, 12):
        w._on_step(Step(n, "x" * 400, "Note: " + "https://mikesmoddingworkshop.com/" * 6, {}, None))
        w._on_frame(buf.getvalue())
        _pump(app, 0.05)
    _pump(app, 0.3)
    assert (w.width(), w.height()) == size
    w.close()


def test_clickable_pane_and_hand_over(monkeypatch):
    """Clicking the page while the agent drives takes over; the bar and button follow."""
    import io
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    w = mw.MainWindow()
    w.resize(1200, 760)
    w.show()

    class Session:
        def __init__(self):
            self.log = []
        def mouse(self, *a):
            self.log.append(("mouse",) + a)
        def take_control(self, why=""):
            self.log.append(("take",))
        def hand_back(self):
            self.log.append(("back",))
        def go_to(self, a):
            self.log.append(("go", a))
        def key(self, ev):
            self.log.append(("key", ev[0]["key"]))
        def type_text(self, t):
            self.log.append(("text", t))
    s = Session()
    w.browser = s
    w.shot.session = s
    buf = io.BytesIO()
    Image.new("RGB", (1440, 900), (240, 240, 240)).save(buf, "JPEG")
    w._on_frame(buf.getvalue())
    w._show_driver("agent", "")
    _pump(app, 0.3)
    assert w.control_btn.isVisible() and w.control_btn.text() == "Take control"
    assert "agent is driving" in w.driver_bar.text()

    # Click the middle of the page: you take over and the click reaches the page.
    r = w.shot._img_rect
    mid = QPointF(r.x() + r.width() / 2, r.y() + r.height() / 2)
    ev = QMouseEvent(QMouseEvent.MouseButtonPress, mid, mid, mid, mw.Qt.LeftButton, mw.Qt.LeftButton, mw.Qt.NoModifier)
    w.shot.mousePressEvent(ev)
    assert ("take",) in s.log
    m = next(x for x in s.log if x[0] == "mouse")
    assert m[1] == "press" and abs(m[2] - 0.5) < 0.01 and abs(m[3] - 0.5) < 0.01

    w._show_driver("you", "This page wants you to prove you're a person")
    _pump(app, 0.2)
    assert w.control_btn.text() == "Hand back" and "Your turn" in w.driver_bar.text()
    w._control_clicked()
    assert s.log[-1] == ("back",)

    w.address.setText("bom.gov.au")
    w._go_address()
    assert s.log[-1] == ("go", "bom.gov.au")
    w._show_driver("idle", "")
    assert not w.control_btn.isVisible()
    w.browser = None
    w.close()


def test_pages_guide_and_problems(monkeypatch, tmp_path):
    """The rail opens each page, the guide has a tip for each, and a problem stays up with its buttons."""
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    monkeypatch.setattr(mw.Config, "save", lambda self: None)
    cfg = mw.Config(server_mode="remote", server_address="10.0.0.20",
                    guide_done=["setup", "type", "run", "watch", "answer"])
    monkeypatch.setattr(mw.Config, "load", classmethod(lambda cls: cfg))
    w = mw.MainWindow()
    w.show()
    _pump(app)
    assert "new layout" in w.guide.bubble.title.text()          # he used the old one
    w.guide.bubble.button.click()
    assert not w.guide.bubble.isVisible()
    for key, page in w.pages.items():
        w.rail.buttons[key].click()
        _pump(app, 0.5)
        assert page.isVisible() and w.guide.bubble.isVisible() == (key != "drive")
        assert not w._guide_over_pane()
    w.rail.guide_btn.click()
    assert "new-look" not in [s.key for s in w.guide.steps]

    w.rail.buttons["drive"].click()
    tried = []
    monkeypatch.setattr(w, "start_server", lambda: tried.append(1))
    w._on_server_failed("Couldn't reach 10.0.0.20:11434.")
    _pump(app, 0.2)
    assert w.notice.isVisible() and w.retry_btn.isVisible() and "10.0.0.20" in w.notice.text.text()
    buttons = {b.text(): b for b in w.notice.findChildren(mw.QPushButton) if b.isVisible()}
    assert list(buttons) == ["Try again", "Change settings", "Close"]
    buttons["Try again"].click()
    assert tried and not w.notice.isVisible()

    # Your turn: from any page, the browser comes up and the rail says so.
    w.go("history")
    w._show_driver("you", "This page wants you to prove you're a person")
    assert w.rail.buttons["drive"].dot
    w._on_turn("")
    assert w.page == "drive"
    w.close()


def test_every_page_fits_a_laptop_screen(monkeypatch):
    """A 1080p laptop at 125% leaves about 1536 x 784 for the window. Nothing may need more."""
    app = _app()
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    w = mw.MainWindow()
    w.show()
    w.setMaximumSize(1536, 784)
    w.setMinimumSize(1536, 784)              # the test screen is smaller than a laptop's
    for key, page in w.pages.items():
        w.go(key)
        _pump(app, 0.2)
        need = page.minimumSizeHint()
        assert need.height() <= page.height() and need.width() <= page.width(), (key, need, page.size())
    small = w.stack.minimumSizeHint()        # and it can still be made small enough to sit beside another window
    assert small.width() <= 1120 - 104 - 28 and small.height() <= 600, small
    w.close()
