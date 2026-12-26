"""The Settings page: where the model runs, the browser, and where your files are, all in view."""

from pathlib import Path
from typing import Callable

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ..config import MODELS, OLLAMA_PULL_NAME, Config
from ..paths import data_dir, leads_dir, runs_dir
from ..recorder import recordings_dir
from . import theme
from .dialogs import AddressRow, where_choices
from .widgets import Stepper

START_PAGE = Config().start_page


class SettingsPage(QWidget):
    def __init__(self, cfg: Config, on_save: Callable[[], None], open_path: Callable[[Path], None]):
        super().__init__()
        self.setObjectName("page")
        self.cfg = cfg
        self.on_save = on_save
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(theme.label("Settings", "h1"))

        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addWidget(self._model(), 1)
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self._browser())
        right.addWidget(self._files(open_path))
        right.addStretch()
        cols.addLayout(right, 1)
        lay.addLayout(cols)
        lay.addStretch()

        foot, fl = theme.card(margins=(18, 10, 12, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.state = theme.label("", "muted")
        self.undo_btn = QPushButton("Undo changes")
        self.undo_btn.clicked.connect(self.load)
        self.save_btn = QPushButton("Save settings")
        self.save_btn.setObjectName("primary")
        self.save_btn.setMinimumSize(170, 40)
        self.save_btn.clicked.connect(self.save)
        row.addWidget(self.state, 1)
        row.addWidget(self.undo_btn)
        row.addWidget(self.save_btn)
        fl.addLayout(row)
        lay.addWidget(foot)

        for signal in (self.there.toggled, self.address.edit.textChanged, self.remote_model.textChanged,
                       self.share.toggled, self.model.currentIndexChanged, self.cap.valueChanged,
                       self.browser_window.toggled, self.direct_view.toggled, self.start_page.textChanged,
                       self.max_steps.valueChanged):
            signal.connect(self._changed)
        self.load()

    # ---------- layout ----------

    def _model(self):
        box, bl = theme.card(spacing=9)
        bl.addWidget(theme.label("Where the model runs", "h2"))
        self.here, self.there = where_choices()
        bl.addWidget(self.here)
        bl.addWidget(self.there)
        bl.addSpacing(4)

        self.far_box = QWidget()
        fl = QVBoxLayout(self.far_box)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(6)
        self.address = AddressRow("")
        self.remote_model = QLineEdit()
        self.remote_model.setToolTip(f"Usually {OLLAMA_PULL_NAME}")
        fl.addWidget(theme.label("Address of that PC", "field"))
        fl.addWidget(self.address)
        fl.addSpacing(6)
        fl.addWidget(theme.label("Ollama model", "field"))
        fl.addWidget(self.remote_model)
        fl.addWidget(theme.label("The app downloads this on the other PC if it isn't there yet.", "small", wrap=True))
        bl.addWidget(self.far_box)

        self.near_box = QWidget()
        nl = QVBoxLayout(self.near_box)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(6)
        self.model = QComboBox()
        for key, m in MODELS.items():
            self.model.addItem(f"{m.label}  ({m.size_gb:.1f} GB download)", key)
        self.cap = QDoubleSpinBox()
        self.cap.setRange(4, 48)
        self.cap.setDecimals(1)
        self.cap.setSuffix(" GB")
        self.share = QCheckBox("Share this PC's model on my network, so a laptop can use it")
        nl.addWidget(theme.label("Model", "field"))
        nl.addWidget(self.model)
        nl.addSpacing(6)
        nl.addWidget(theme.label("Keep the model's graphics memory under", "field"))
        nl.addWidget(Stepper(self.cap))
        nl.addSpacing(6)
        nl.addWidget(self.share)
        bl.addWidget(self.near_box)
        self.there.toggled.connect(self._which)
        bl.addStretch()
        return box

    def _browser(self):
        box, bl = theme.card(spacing=9)
        bl.addWidget(theme.label("Browser and jobs", "h2"))
        self.start_page = QLineEdit()
        self.start_page.setAccessibleName("Start page")
        self.start_page.setPlaceholderText(START_PAGE)
        bl.addWidget(theme.label("Start page", "field"))
        bl.addWidget(self.start_page)
        bl.addSpacing(2)
        self.direct_view = QCheckBox("Show Chrome itself in the app (no lag). Untick to use a live picture")
        self.browser_window = QCheckBox("Also show the browser in its own window")
        bl.addWidget(self.direct_view)
        bl.addWidget(self.browser_window)
        bl.addSpacing(2)
        self.max_steps = QSpinBox()
        self.max_steps.setRange(10, 100)
        self.max_steps.setSingleStep(5)
        self.max_steps.setSuffix(" steps")
        self.max_steps.setAccessibleName("Longest a job can go")
        bl.addWidget(theme.label("Longest a job can go", "field"))
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(Stepper(self.max_steps))
        row.addWidget(theme.label("Then it stops and tells you what it found so far.", "small", wrap=True), 1)
        bl.addLayout(row)
        return box

    @staticmethod
    def _files(open_path):
        box, bl = theme.card(spacing=9)
        bl.addWidget(theme.label("Your files", "h2"))
        bl.addWidget(theme.label("Updates never touch these.", "muted"))
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, (words, where) in enumerate((("Past jobs", runs_dir), ("Leads", leads_dir),
                                            ("Recordings", recordings_dir), ("Settings, sign-ins and log", data_dir))):
            b = QPushButton("  " + words)
            b.setIcon(theme.icon("folder", theme.TEXT, 16))
            b.clicked.connect(lambda _=False, w=where: open_path(w()))
            grid.addWidget(b, i // 2, i % 2)
        bl.addLayout(grid)
        return box

    def _which(self, *_) -> None:
        far = self.there.isChecked()
        self.far_box.setVisible(far)
        self.near_box.setVisible(not far)

    # ---------- the values ----------

    def load(self) -> None:
        """Puts what's saved back on the page."""
        c = self.cfg
        (self.there if c.server_mode == "remote" else self.here).setChecked(True)
        self.address.edit.setText(c.server_address)
        self.address.result.hide()
        self.remote_model.setText(c.remote_model)
        self.share.setChecked(c.share_on_network)
        self.model.setCurrentIndex(list(MODELS).index(c.model) if c.model in MODELS else 0)
        self.cap.setValue(c.vram_cap_gb)
        self.browser_window.setChecked(c.browser_window)
        self.direct_view.setChecked(c.direct_view)
        self.start_page.setText(c.start_page)
        self.max_steps.setValue(c.max_steps)
        self._which()
        self._changed()

    def _values(self) -> dict:
        return {"server_mode": "remote" if self.there.isChecked() else "local",
                "server_address": self.address.text(),
                "remote_model": self.remote_model.text().strip() or OLLAMA_PULL_NAME,
                "share_on_network": self.share.isChecked(),
                "model": self.model.currentData(),
                "vram_cap_gb": self.cap.value(),
                "browser_window": self.browser_window.isChecked(),
                "direct_view": self.direct_view.isChecked(),
                "start_page": self.start_page.text().strip() or START_PAGE,
                "max_steps": self.max_steps.value()}

    def _differs(self, *names) -> bool:
        new = self._values()
        old = {n: getattr(self.cfg, n) for n in new}
        old["vram_cap_gb"] = round(float(old["vram_cap_gb"]), 1)       # the box shows one decimal
        return any(new[n] != old[n] for n in names or new)

    @property
    def dirty(self) -> bool:
        return self._differs()

    def _changed(self, *_) -> None:
        self.save_btn.setEnabled(self.dirty)
        self.undo_btn.setEnabled(self.dirty)
        self.state.setText("You have changes that aren't saved yet." if self.dirty else "Everything is saved.")

    def save(self) -> bool:
        """Checks the other PC answers, keeps the settings, and tells the window. False if it isn't there."""
        if self.there.isChecked() and self._differs("server_mode", "server_address") and not self.address.check():
            self.state.setText("Not saved: that PC didn't answer. Fix the address, or press Undo changes.")
            return False
        self.model_changed = self._differs("server_mode", "server_address", "remote_model", "share_on_network",
                                           "model", "vram_cap_gb")
        self.browser_changed = self._differs("browser_window", "direct_view", "start_page")
        for name, value in self._values().items():
            setattr(self.cfg, name, value)
        self.cfg.save()
        self._changed()
        self.on_save()
        return True
