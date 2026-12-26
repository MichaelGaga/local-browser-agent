"""A job's answer: the text on the left, the pictures on the right.

It opens by itself in its own window when a job ends, and the History page shows the same
panel for any past job. The big picture is the page as the job finished; the strip under it
holds every step's picture, so you can see how the agent got there. Copy or save any picture,
or open it full size."""

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRect, QSize, Qt, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QGuiApplication, QIcon, QImage, QPainter, QPixmap,
                           QTextBlockFormat, QTextCursor)
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QListView, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from ..dates import stamp
from ..winthumb import fit
from . import theme

FINAL_NAME = "final_page.jpg"


def keep_lines(text: str) -> str:
    """Markdown runs lines together unless they end in two spaces, which made a list of leads one long blob."""
    return re.sub(r"(?<=\S)[ \t]*\n(?=[^\n])", "  \n", text)


class PictureView(QWidget):
    """One picture, fitted to the room it has. Double-click opens it full size."""

    def __init__(self):
        super().__init__()
        self.image: Optional[QImage] = None
        self.path: Optional[Path] = None
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(240, 160)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Double-click to open the picture full size")

    def show_file(self, path: Optional[Path]):
        img = QImage(str(path)) if path else QImage()
        self.image = None if img.isNull() else img
        self.path = path if self.image is not None else None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self.rect()
        p.fillRect(r, QColor(theme.RAISED))
        if self.image is None:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font(14))
            p.drawText(r, Qt.AlignCenter, "No pictures for this job")
            return
        img = self.image.scaled(r.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage(QRect(*fit(img.width(), img.height(), r.width(), r.height())), img)

    def mouseDoubleClickEvent(self, _):
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path)))


class AnswerPanel(QWidget):
    def __init__(self, parent=None, flags=Qt.Widget):
        super().__init__(parent, flags)
        self.run_dir: Optional[Path] = None
        self._build()

    # ---------- layout ----------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.lay = lay

        head = QHBoxLayout()
        head.setSpacing(12)
        self.title = theme.label("Answer", "h1")
        head.addWidget(self.title)
        self.chip = theme.label("", "muted")
        head.addWidget(self.chip, 0, Qt.AlignBottom)
        head.addStretch()
        lay.addLayout(head)
        self.asked = theme.label("", "muted", wrap=True)
        self.asked.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.asked.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        lay.addWidget(self.asked)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # Left: the answer text.
        text_card, tl = theme.card(spacing=8, margins=(16, 12, 12, 12))
        self.text = QTextBrowser()
        self.text.setObjectName("answer")
        self.text.setOpenExternalLinks(True)
        self.text.setFont(theme.font(15))
        self.text.setMinimumWidth(260)
        tl.addWidget(self.text, 1)
        copy = QPushButton("  Copy text")
        copy.setIcon(theme.icon("copy", theme.TEXT, 16))
        copy.clicked.connect(self.copy_text)
        self.folder_btn = QPushButton("  Run folder")
        self.folder_btn.setIcon(theme.icon("folder", theme.TEXT, 16))
        self.folder_btn.setToolTip("Open the folder with every step's picture from this job")
        self.folder_btn.clicked.connect(self.open_folder)
        tl.addLayout(_row(copy, self.folder_btn))
        split.addWidget(text_card)

        # Right: the pictures.
        pic_card, pl = theme.card(spacing=8, margins=(12, 12, 12, 12))
        self.picture = PictureView()
        pl.addWidget(self.picture, 1)
        self.caption = theme.label("", "small")
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        pl.addWidget(self.caption)
        self.strip = QListWidget()
        self.strip.setObjectName("strip")
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(QSize(112, 70))
        self.strip.setSpacing(3)
        self.strip.setFixedHeight(122)
        self.strip.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.strip.currentItemChanged.connect(self._pick)
        pl.addWidget(self.strip)
        buttons = []
        for label, icon, slot, tip in (("  Copy", "copy", self.copy_picture, "Copy this picture"),
                                       ("  Save", "save", self.save_picture, "Save this picture"),
                                       ("  Full size", "search", self.open_picture, "Open this picture full size")):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setIcon(theme.icon(icon, theme.TEXT, 16))
            b.clicked.connect(slot)
            buttons.append(b)
        pl.addLayout(_row(*buttons))
        split.addWidget(pic_card)
        split.setSizes([460, 740])
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)

    # ---------- filling it ----------

    def show_result(self, job: str, answer: str, run_dir: Optional[Path],
                    steps: list[tuple[str, Optional[str]]], ok: bool = True, took: str = "", when: str = ""):
        """steps: (caption, picture path) for each step, oldest first. when: "" means just now."""
        self.run_dir = Path(run_dir) if run_dir else None
        self.title.setText("Answer" if ok else "The job stopped")
        n = len(steps)
        bits = [when or stamp()] + ([f"took {took}"] if took else []) + [f"{n} step{'s' if n != 1 else ''}"]
        self.asked.setText(f"You asked: {job.strip()}" if job.strip() else "")
        self.asked.setToolTip(job.strip())
        self.asked.ensurePolished()                  # two whole lines; the rest is in its tooltip
        self.asked.setMaximumHeight(2 * self.asked.fontMetrics().lineSpacing() + 2)
        self.asked.setVisible(bool(job.strip()))
        self.chip.setText("  ·  ".join(bits))
        self.text.setMarkdown(keep_lines(answer) or "_No answer came back._")
        self._space_out()

        self.strip.clear()
        pictures: list[tuple[str, Path]] = []
        final = self.run_dir / FINAL_NAME if self.run_dir else None
        if final and final.exists():
            pictures.append(("End", final))
        for caption, path in reversed(steps):
            if path and Path(path).exists():
                pictures.append((caption, Path(path)))
        for caption, path in pictures:
            pix = QPixmap(str(path))
            if pix.isNull():
                continue
            small = pix.scaled(224, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            icon = QIcon(small)
            icon.addPixmap(small, QIcon.Selected)          # keep its real colours when it's the picked one
            item = QListWidgetItem(icon, caption.split(":")[0])
            item.setData(Qt.UserRole, str(path))
            item.setData(Qt.UserRole + 1, caption)
            item.setToolTip(caption)
            self.strip.addItem(item)
        self.strip.setVisible(self.strip.count() > 0)
        if self.strip.count():
            self.strip.setCurrentRow(0)
        else:
            self.picture.show_file(None)
            self.caption.setText("")

    def _space_out(self):
        """Room between the lines and paragraphs, so a long answer is easy to read."""
        room = QTextBlockFormat()
        room.setBottomMargin(9)
        room.setLineHeight(125, QTextBlockFormat.ProportionalHeight.value)
        cursor = QTextCursor(self.text.document())
        cursor.select(QTextCursor.Document)
        cursor.mergeBlockFormat(room)

    def _pick(self, item: Optional[QListWidgetItem], _prev=None):
        if not item:
            return
        self.picture.show_file(Path(item.data(Qt.UserRole)))
        self.caption.setText("The page when the job ended" if item.text() == "End" else item.data(Qt.UserRole + 1))

    # ---------- buttons ----------

    def copy_text(self):
        QGuiApplication.clipboard().setText(self.text.toPlainText())

    def copy_picture(self):
        if self.picture.image is not None:
            QGuiApplication.clipboard().setImage(self.picture.image)

    def save_picture(self):
        if self.picture.path is None:
            return
        start = str(Path.home() / "Pictures" / (stamp().replace(" ", "_") + self.picture.path.suffix))
        dest, _ = QFileDialog.getSaveFileName(self, "Save picture", start, "Pictures (*.png *.jpg)")
        if dest:
            self.picture.image.save(dest)

    def open_picture(self):
        if self.picture.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.picture.path)))

    def open_folder(self):
        if self.run_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.run_dir)))


def _row(*buttons) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(8)
    for b in buttons:
        row.addWidget(b)
    row.addStretch()
    return row


class AnswerWindow(AnswerPanel):
    """The same panel in a window of its own, opened when a job ends."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("Answer")
        self.setObjectName("page")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.lay.setContentsMargins(20, 16, 20, 18)
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.setMinimumWidth(110)
        close.clicked.connect(self.close)
        foot = QHBoxLayout()
        foot.addStretch()
        foot.addWidget(close)
        self.lay.addLayout(foot)
        room = self.screen().availableGeometry() if self.screen() else None
        self.resize(min(1240, room.width() - 60) if room else 1240, min(780, room.height() - 60) if room else 780)
        if room:
            self.move(room.center() - self.rect().center())

    def show_result(self, *a, **kw):
        super().show_result(*a, **kw)
        self.show()
        self.raise_()
        self.activateWindow()
