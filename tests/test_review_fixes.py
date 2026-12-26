"""Faults found in the 26-Dec-2026 review, so they stay fixed."""

import json
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lba import browser, config, recorder, runner, server
from lba.browser import web_address
from lba.config import Config
from lba.ui import answer_window, dialogs, main_window as mw


def _window(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw.MainWindow, "begin", lambda self: None)
    monkeypatch.setattr(mw, "gpu_info", lambda: None)
    monkeypatch.setattr(mw.Config, "save", lambda self: None)            # leave the guide as it was
    return mw.MainWindow()


def _pump(until, secs=5):
    end = time.time() + secs
    while time.time() < end and not until():
        QApplication.processEvents()
        time.sleep(0.01)
    return until()


def test_addresses():
    assert web_address(" bom.gov.au ") == "https://bom.gov.au"
    assert web_address("localhost:3000/x") == "http://localhost:3000/x"
    assert web_address("10.0.0.20:11434") == "http://10.0.0.20:11434"
    assert web_address("192.168.1.1") == "http://192.168.1.1"
    assert web_address("172.200.1.1") == "https://172.200.1.1"
    assert web_address("file:///C:/My Docs/a.html") == "file:///C:/My Docs/a.html"
    assert web_address("ufc 324 odds").startswith("https://www.bing.com/search?q=ufc+324")
    assert web_address("plumbers").startswith("https://www.bing.com/search")


def test_a_damaged_settings_file_is_kept_not_wiped(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_path", lambda: tmp_path / "config.json")
    Config(server_address="10.0.0.20", saved_jobs=[{"title": "a", "text": "b"}]).save()
    assert Config.load().server_address == "10.0.0.20" and [p.name for p in tmp_path.iterdir()] == ["config.json"]
    whole = (tmp_path / "config.json").read_text()
    (tmp_path / "config.json").write_text(whole[:60])
    assert Config.load().server_address == ""
    assert (tmp_path / "config.damaged.json").read_text() == whole[:60]


def test_a_save_that_fails_leaves_the_old_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_path", lambda: tmp_path / "config.json")
    Config(server_address="10.0.0.20").save()

    def full(*a):
        raise OSError("disk full")
    monkeypatch.setattr(config.os, "replace", full)
    Config(server_address="other").save()                         # no crash
    assert json.loads((tmp_path / "config.json").read_text())["server_address"] == "10.0.0.20"


def test_an_old_connection_attempt_cannot_speak_over_the_new_one(monkeypatch):
    """Change the PC's address while the first try is still waiting: its late failure is ignored."""
    w = _window(monkeypatch)
    monkeypatch.setattr(w, "open_browser", lambda: None)
    let_go = threading.Event()

    class Slow:
        def start(self, *a):
            let_go.wait(5)
            raise server.ServerError("the old PC isn't there")

    class Quick:
        def start(self, *a):
            return 8.0

        def stop(self):
            pass
    w.cfg.server_mode, w.server = "remote", Slow()
    w.start_server()
    w.server = Quick()
    w.start_server()
    assert _pump(lambda: w.state == "ready")
    let_go.set()
    assert not _pump(lambda: w.state != "ready", 0.6) and w.notice.isHidden()
    w.close()


def test_a_stopped_model_does_not_start_again():
    s = server.LlamaServer(Config())
    s.stop()
    try:
        s._launch(16384, lambda t: None)
        raise AssertionError("it launched")
    except server.ServerError as e:
        assert str(e) == "Stopped."


def test_two_replays_in_one_minute_keep_their_own_folders():
    a = runner.run_folder("Replay Maps leads")
    a.mkdir(parents=True)
    assert runner.run_folder("Replay Maps leads") != a


def test_a_list_of_leads_stays_one_to_a_line():
    QApplication.instance() or QApplication([])
    panel = answer_window.AnswerPanel()
    panel.show_result("leads", "2 new leads:\nMat's Mowing | Robina | 0400 000 001\nJim's | Nerang | no phone shown\n\nDone",
                      None, [])
    lines = [x.strip() for x in panel.text.toPlainText().replace("\u2028", "\n").splitlines() if x.strip()]
    assert lines == ["2 new leads:", "Mat's Mowing | Robina | 0400 000 001", "Jim's | Nerang | no phone shown", "Done"]


def test_a_stray_enter_never_says_yes():
    QApplication.instance() or QApplication([])
    d = dialogs.AskDialog(None, "Buy it for $5?")
    d.show()
    said = []
    d.accepted.connect(lambda: said.append("yes"))
    QTest.keyClick(d.reply, Qt.Key_Return)
    assert not said and d.isVisible()
    QTest.keyClicks(d.reply, "yes")
    QTest.keyClick(d.reply, Qt.Key_Return)
    assert said == ["yes"]


def test_a_new_recording_never_lands_on_an_old_one():
    QApplication.instance() or QApplication([])
    acts = [recorder.Act("open", value="https://example.com")]
    recorder.Recording("My recording", acts).save()
    try:
        d = dialogs.RecordingDialog(None, list(acts))
        assert d.name.text() == "My recording 2" and d.save_btn.text() == "Save recording"
        d.name.setText("My recording")
        assert d.save_btn.text() == "Replace the old one"
    finally:
        recorder.delete("My recording")


def test_passwords_are_never_written_down():
    rec = recorder.Recorder()
    told, steps = [], []
    rec.on_event, rec.on_secret, rec.on = steps.append, lambda: told.append(1), True
    rec._event({"kind": "secret"})
    assert told == [1] and not steps and not rec.acts
    assert "type === 'password'" in recorder.RECORD_JS


def test_a_job_pressed_early_runs_once_the_browser_is_open(monkeypatch):
    w = _window(monkeypatch)

    class Browser:
        ready, is_open, error = threading.Event(), False, ""

        def close(self):
            pass
    w.browser = Browser()
    w._on_server_ready(7.0)
    began = []
    monkeypatch.setattr(w, "_job_begins", lambda job, words: began.append(job))
    monkeypatch.setattr(mw, "JobRunner", lambda *a, **kw: type("R", (), {
        "start": lambda self, job: None, "busy": lambda self: False, "stop": lambda self: None})())
    w.job.setPlainText("Tell me the forecast")
    w.run_job()
    w.run_job()                                 # pressing twice still means one job
    assert not began
    w.browser.is_open = True
    assert _pump(lambda: began) and not _pump(lambda: len(began) > 1, 1.0)
    w.browser = None
    w.close()


def test_a_crash_before_leaves_no_restore_pages_bubble(tmp_path):
    (tmp_path / "Default").mkdir()
    prefs = tmp_path / "Default" / "Preferences"
    prefs.write_text('{"profile":{"exit_type":"Crashed","name":"Zoë"}}', encoding="utf-8")
    browser._forget_crash(tmp_path)
    assert prefs.read_text(encoding="utf-8") == '{"profile":{"exit_type":"Normal","name":"Zoë"}}'
    browser._forget_crash(tmp_path / "new")                       # nothing there yet
