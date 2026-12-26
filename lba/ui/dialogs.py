"""The pop-ups: the agent's question, a quick job's blanks, saving a recording, and where the model runs."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QPushButton, QVBoxLayout, QWidget)

from .. import quick_jobs, recorder, remote
from ..config import OLLAMA_AGENT_NAME, Config
from ..remote import RemoteError
from . import theme
from .widgets import pick_or_type


def _body(dialog: QDialog) -> QVBoxLayout:
    lay = QVBoxLayout(dialog)
    lay.setContentsMargins(24, 22, 24, 20)
    lay.setSpacing(12)
    return lay


def _buttons(left, *right) -> QHBoxLayout:
    """The row at the bottom of a pop-up: one button on the left, the rest on the right."""
    row = QHBoxLayout()
    row.setSpacing(10)
    if left is not None:
        row.addWidget(left)
    row.addStretch()
    for b in right:
        if b is not None:
            row.addWidget(b)
    return row


def _ask(text: str) -> QLabel:
    """A form's label, level with the middle of its box."""
    lab = theme.label(text, "field")
    lab.setMinimumHeight(38)
    return lab


class AskDialog(QDialog):
    """Fara stops before anything you can't undo and asks. This is that question."""

    def __init__(self, parent, question: str):
        super().__init__(parent)
        self.setWindowTitle("The agent needs your OK")
        lay = _body(self)
        top = QHBoxLayout()
        top.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(theme.icon_pixmap("warning", theme.TEXT, 30))
        mark.setFixedSize(46, 46)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(f"background:{theme.YELLOW}; border-radius:9px;")
        q = theme.label(question, "h2", wrap=True)
        top.addWidget(mark, 0, Qt.AlignTop)
        top.addWidget(q, 1)
        lay.addLayout(top)
        lay.addWidget(theme.label("Tell it what to do, or just press Go ahead:", "muted"))
        self.reply = QLineEdit()
        self.reply.setPlaceholderText("Yes, go ahead.")
        lay.addWidget(self.reply)
        stop = QPushButton("Stop the job")
        stop.setObjectName("danger")
        go = QPushButton("Go ahead")
        go.setObjectName("primary")
        for b in (stop, go):                    # it can pop up while you're typing, so a stray Enter
            b.setAutoDefault(False)             # must never say yes to buying or sending something
        self.reply.returnPressed.connect(lambda: self.reply.text().strip() and self.accept())
        stop.clicked.connect(self.reject)
        go.clicked.connect(self.accept)
        lay.addSpacing(4)
        lay.addLayout(_buttons(stop, None, go))
        self.setMinimumWidth(520)

    def answer(self) -> str:
        if self.exec() != QDialog.Accepted:
            return ""
        return self.reply.text().strip() or "Yes, go ahead."


class FillDialog(QDialog):
    """Asks for a quick job's blanks, with the starting answers already in."""

    def __init__(self, parent, job: quick_jobs.QuickJob):
        super().__init__(parent)
        self.job = job
        self.setWindowTitle(job.title)
        lay = _body(self)
        lay.addWidget(theme.label(job.title, "h2"))
        lay.addWidget(theme.label(job.tip, "muted", wrap=True))
        form = QFormLayout()
        form.setSpacing(10)
        self.boxes = {}
        for b in job.blanks:
            if b.choices:
                pick = pick_or_type(b.choices, b.default)
                box = pick.lineEdit()
                field = pick
            else:
                box = field = QLineEdit(b.default)
            box.setPlaceholderText(b.hint)
            box.textChanged.connect(self._check)
            form.addRow(_ask(b.question), field)
            self.boxes[b.name] = box
        lay.addLayout(form)
        cancel = QPushButton("Cancel")
        self.go = QPushButton("Run it")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        lay.addSpacing(4)
        lay.addLayout(_buttons(None, cancel, self.go))
        self._check()
        self.setMinimumWidth(500)
        first_empty = next((x for x in self.boxes.values() if not x.text()), None)
        (first_empty or next(iter(self.boxes.values()))).setFocus()

    def answers(self) -> dict:
        return {name: box.text() for name, box in self.boxes.items()}

    def _check(self):
        self.go.setEnabled(all(box.text().strip() for box in self.boxes.values()))


class RecordingDialog(QDialog):
    """After recording: name it, tap typed words to make fill-ins, and save."""

    def __init__(self, parent, acts: list):
        super().__init__(parent)
        name = "Maps leads" if recorder.is_maps(acts) else "My recording"
        self.rec = recorder.Recording(recorder.free_name(name), acts)      # never over one you have
        self.setWindowTitle("Save your recording")
        lay = _body(self)
        lay.addWidget(theme.label(f"I wrote down {len(acts)} steps", "h2"))
        self.steps = QListWidget()
        self.steps.setObjectName("plain")
        self.steps.setFixedHeight(min(300, 24 + 29 * max(3, len(acts))))
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.steps)
        lay.addWidget(theme.label("Tap a word you typed to make it a fill-in, so each run can use a "
                                  "different one:", wrap=True))
        self.chip_row = QGridLayout()
        self.chip_row.setSpacing(6)
        self.chips = {}
        phrases = recorder.typed_phrases(acts)
        for i, phrase in enumerate(phrases):
            chip = theme.tick_button(phrase)
            chip.toggled.connect(lambda on, p=phrase: self._tap(p, on))
            self.chip_row.addWidget(chip, i // 5, i % 5)
            self.chips[phrase] = chip
        if not phrases:
            none = theme.label("You didn't type anything, so there's nothing to swap. It will replay as is.",
                               "muted")
            self.chip_row.addWidget(none, 0, 0)
        self.chip_row.setColumnStretch(5, 1)
        lay.addLayout(self.chip_row)
        self.blank_note = theme.label("", "small", wrap=True)
        lay.addWidget(self.blank_note)
        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(self.rec.title)
        self.name.setAccessibleName("Name")
        self.name.textChanged.connect(self._check)
        self.question = QLineEdit(recorder.MAPS_QUESTION if recorder.is_maps(acts) else "")
        self.question.setCursorPosition(0)
        self.question.setPlaceholderText("Optional: a question the model answers from the last page")
        self.question.setToolTip("After the steps, the model reads the last page once and answers this.\n"
                                 "Leave it empty and the replay just does the steps.")
        form.addRow(_ask("Name"), self.name)
        form.addRow(_ask("Then ask"), self.question)
        lay.addLayout(form)
        drop = QPushButton("Throw away")
        drop.setObjectName("danger")
        self.save_btn = QPushButton("Save recording")
        self.save_btn.setObjectName("primary")
        self.save_btn.setDefault(True)
        drop.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self.accept)
        lay.addSpacing(4)
        lay.addLayout(_buttons(drop, None, self.save_btn))
        self.setMinimumWidth(620)
        self._show()
        # A known trade or suburb is almost always what he'll want to swap: tap it for him.
        for phrase, chip in self.chips.items():
            if recorder.guess_blank(phrase, set())[0] in ("business", "area"):
                chip.setChecked(True)

    def _tap(self, phrase: str, on: bool):
        if on:
            taken = {b.name for b in self.rec.blanks}
            name, question, choices = recorder.guess_blank(phrase, taken)
            if not self.rec.make_blank(phrase, name, question, choices):
                self.chips[phrase].blockSignals(True)
                self.chips[phrase].setChecked(False)
                self.chips[phrase].blockSignals(False)
        else:
            b = next((x for x in self.rec.blanks if x.default == phrase), None)
            if b:
                self.rec.drop_blank(b.name)
        self._show()

    def _show(self):
        self.steps.clear()
        for i, a in enumerate(self.rec.acts, 1):
            self.steps.addItem(f"{i}. {a.words(self.rec.defaults())}")
        if self.rec.blanks:
            self.blank_note.setText("Each run will ask for: " + ", ".join(
                f"{b.question.rstrip('?')} (was “{b.default}”)" for b in self.rec.blanks))
        else:
            self.blank_note.setText("")
        self.blank_note.setVisible(bool(self.rec.blanks))
        self._check()

    def _check(self, *_):
        name = self.name.text().strip()
        self.save_btn.setEnabled(bool(name) and bool(self.rec.acts))
        self.save_btn.setText("Save recording" if not name or recorder.free_name(name) == name
                              else "Replace the old one")

    def result_recording(self) -> recorder.Recording:
        self.rec.title = self.name.text().strip()
        self.rec.question = self.question.text().strip()
        return self.rec


def recording_job(rec: recorder.Recording) -> quick_jobs.QuickJob:
    """A recording's fill-ins, as a quick job, so the usual fill-in pop-up can ask for them."""
    blanks = tuple(quick_jobs.Blank(b.name, b.question, b.default, "several? split them with commas",
                                    tuple(b.choices)) for b in rec.blanks)
    return quick_jobs.QuickJob(rec.title, "", f"Replays your recording, {len(rec.acts)} steps, "
                               "without the model. Put several, split by commas, to run it for each.", blanks)


def check_address(address: str) -> tuple[bool, str]:
    """Quick look at the other PC: is it there, what is it running, does it have Fara."""
    QGuiApplication.setOverrideCursor(QCursor(Qt.WaitCursor))
    try:
        base = remote.normalize(address)
        kind = remote.detect(base)
        models = remote.list_models(base, kind)
        if kind == "ollama":
            have = [m for m in models if "fara" in m.lower()]
            head = f"Found Ollama {remote.ollama_version(base)} at {remote.short(base)}."
            if any(m.startswith(OLLAMA_AGENT_NAME) for m in have):
                return True, head + " It already has fara-agent set up."
            if have:
                return True, head + " It has Fara; the app sets up fara-agent when it starts."
            return True, head + " Fara isn't on it yet; the app will download it there (about 8 GB)."
        return True, (f"Found a llama.cpp server at {remote.short(base)} running "
                      f"{', '.join(models) or 'no model'}.")
    except RemoteError as e:
        return False, str(e)
    finally:
        QGuiApplication.restoreOverrideCursor()


class AddressRow(QWidget):
    """Address box, a Check button and the result under it."""

    def __init__(self, address: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QHBoxLayout()
        self.edit = QLineEdit(address)
        self.edit.setAccessibleName("Address of the other PC")
        self.edit.setPlaceholderText("e.g. 10.0.0.20  (Ollama's port 11434 is added for you)")
        check = QPushButton("Check")
        check.clicked.connect(self.check)
        row.addWidget(self.edit, 1)
        row.addWidget(check)
        lay.addLayout(row)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.hide()
        lay.addWidget(self.result)
        self.ok = False

    def text(self) -> str:
        return self.edit.text().strip()

    def check(self) -> bool:
        self.ok, msg = check_address(self.text())
        self.result.setStyleSheet(f"color:{theme.GREEN if self.ok else theme.RED}; font-weight:600;")
        self.result.setText(msg)
        self.result.show()
        return self.ok


class ChoiceButton(QPushButton):
    """A big pick-one button: a round dot that fills in, a name, and what it means."""

    def __init__(self, name: str, means: str):
        super().__init__()
        self.setObjectName("choice")
        self.setAccessibleName(f"{name}. {means}")
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(64)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(46, 9, 14, 9)
        lay.setSpacing(1)
        for lab in (theme.label(name, "field"), theme.label(means, "small")):
            lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(lab)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        dot = QRectF(16, self.height() / 2 - 9, 18, 18)
        p.setPen(QPen(QColor(theme.BLUE if on else theme.FAINT), 2))
        p.setBrush(QColor(theme.SURFACE))
        p.drawEllipse(dot)
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.BLUE))
            p.drawEllipse(dot.adjusted(4, 4, -4, -4))


def where_choices() -> tuple[QPushButton, QPushButton]:
    """The two places the model can run, as big buttons where one is always picked."""
    return (ChoiceButton("On this PC", "Downloads the model here (about 9 GB). Needs an NVIDIA card."),
            ChoiceButton("On another PC on my network",
                         "Uses that PC's Ollama. This PC only runs the agent's browser."))


class WhereDialog(QDialog):
    """First run: where does the model run? One tap, plus the address if it's another PC."""

    def __init__(self, parent, cfg: Config):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Where does the model run?")
        lay = _body(self)
        lay.addWidget(theme.label("Where does the AI model run?", "h2"))
        self.here, self.there = where_choices()
        lay.addWidget(self.here)
        lay.addWidget(self.there)
        self.address = AddressRow(cfg.server_address)
        self.address.hide()
        lay.addWidget(self.address)
        self.there.toggled.connect(self.address.setVisible)
        if cfg.server_mode == "remote":
            self.there.setChecked(True)
        else:
            self.here.setChecked(True)
        go = QPushButton("Continue")
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        lay.addSpacing(4)
        lay.addLayout(_buttons(None, None, go))
        self.setMinimumWidth(560)

    def _go(self):
        if self.there.isChecked():
            if not self.address.check():
                return
            self.cfg.server_mode = "remote"
            self.cfg.server_address = self.address.text()
        else:
            self.cfg.server_mode = "local"
        self.cfg.save()
        self.accept()
