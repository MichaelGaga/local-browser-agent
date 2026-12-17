"""The answer in its own window: the text on the left, the pictures on the right.

It opens by itself when a job ends. The big picture is the page as the job
finished; the strip under it holds every step's picture, so you can see how the
agent got there. Copy or save any picture, or open it full size."""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QGuiApplication, QIcon, QImage, QPainter,
                           QPainterPath, QPixmap)
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QSplitter, QTextBrowser,
                               QVBoxLayout, QWidget)

from ..dates import stamp
from . import theme

FINAL_NAME = "final_page.jpg"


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
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        clip = QPainterPath()
        clip.addRoundedRect(r.adjusted(0, 0, -1, -1), 12, 12)
        p.setClipPath(clip)
        p.fillRect(r, QColor("#0E1117"))
        if self.image is None:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font(13))
            p.drawText(r, Qt.AlignCenter, "No pictures for this job")
            return
        img = self.image.scaled(r.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage((r.width() - img.width()) // 2, (r.height() - img.height()) // 2, img)

    def mouseDoubleClickEvent(self, _):
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path)))


class AnswerWindow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("Answer")
        self.setObjectName("answerWindow")
        self.setStyleSheet(f"QWidget#answerWindow {{ background:{theme.BG}; }}")
        self.run_dir: Optional[Path] = None
        self.resize(1240, 780)
        self._build()

    # ---------- layout ----------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel("Answer")
        self.title.setStyleSheet("font-size:22px; font-weight:600;")
        self.asked = QLabel("")
        self.asked.setObjectName("muted")
        self.asked.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.asked)
        head.addLayout(col, 1)
        self.chip = QLabel("")
        head.addWidget(self.chip, 0, Qt.AlignTop)
        lay.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # Left: the answer text.
        text_card, tl = _card()
        th = QHBoxLayout()
        th.addWidget(theme.card_title("Answer"))
        th.addStretch()
        copy = QPushButton("  Copy text")
        copy.setObjectName("ghost")
        copy.setIcon(theme.icon("copy", theme.MUTED, 15))
        copy.clicked.connect(self.copy_text)
        th.addWidget(copy)
        tl.addLayout(th)
        self.text = QTextBrowser()
        self.text.setObjectName("answer")
        self.text.setOpenExternalLinks(True)
        self.text.setFont(theme.font(15))
        self.text.document().setDefaultStyleSheet(
            f"a {{ color:{theme.ACCENT_2}; }} p {{ margin-bottom:10px; }} li {{ margin-bottom:6px; }}")
        tl.addWidget(self.text, 1)
        split.addWidget(text_card)

        # Right: the pictures.
        pic_card, pl = _card()
        ph = QHBoxLayout()
        ph.addWidget(theme.card_title("Screenshots"))
        self.count = QLabel("0")
        self.count.setObjectName("count")
        ph.addWidget(self.count)
        ph.addStretch()
        self.caption = QLabel("")
        self.caption.setObjectName("muted")
        ph.addWidget(self.caption)
        pl.addLayout(ph)
        self.picture = PictureView()
        pl.addWidget(self.picture, 1)
        self.strip = QListWidget()
        self.strip.setObjectName("strip")
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(QSize(152, 95))
        self.strip.setSpacing(6)
        self.strip.setFixedHeight(150)
        self.strip.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.strip.setStyleSheet(
            f"QListWidget#strip {{ background:transparent; border:none; }}"
            f"QListWidget#strip::item {{ color:{theme.MUTED}; border-radius:8px; padding:4px; }}"
            f"QListWidget#strip::item:selected {{ background:{theme.RAISED}; color:{theme.TEXT};"
            f" border:1px solid {theme.ACCENT}; }}")
        self.strip.currentItemChanged.connect(self._pick)
        pl.addWidget(self.strip)
        row = QHBoxLayout()
        for label, icon, slot in (("  Copy picture", "copy", self.copy_picture),
                                  ("  Save picture", "folder", self.save_picture),
                                  ("  Open full size", "search", self.open_picture)):
            b = QPushButton(label)
            b.setObjectName("ghost")
            b.setIcon(theme.icon(icon, theme.MUTED, 15))
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch()
        pl.addLayout(row)
        split.addWidget(pic_card)
        split.setSizes([480, 740])
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)

        foot = QHBoxLayout()
        self.folder_btn = QPushButton("  Open run folder")
        self.folder_btn.setIcon(theme.icon("folder", theme.TEXT, 15))
        self.folder_btn.clicked.connect(self.open_folder)
        foot.addWidget(self.folder_btn)
        foot.addStretch()
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.clicked.connect(self.close)
        foot.addWidget(close)
        lay.addLayout(foot)

    # ---------- filling it ----------

    def show_result(self, job: str, answer: str, run_dir: Optional[Path],
                    steps: list[tuple[str, Optional[str]]], ok: bool = True, took: str = ""):
        """steps: (caption, picture path) for each step, oldest first."""
        self.run_dir = Path(run_dir) if run_dir else None
        self.title.setText("Answer" if ok else "The job stopped")
        n = len(steps)
        bits = [stamp()] + ([f"took {took}"] if took else []) + [f"{n} step{'s' if n != 1 else ''}"]
        self.asked.setText(f"You asked: {job.strip()}" if job.strip() else "")
        self.asked.setVisible(bool(job.strip()))
        color = theme.GREEN if ok else theme.AMBER
        self.chip.setText(("● Done" if ok else "● Stopped") + "  ·  " + "  ·  ".join(bits))
        self.chip.setStyleSheet(theme.soft_label_style(color) + "padding:5px 12px; border-radius:12px;")
        self.text.setMarkdown(answer or "_No answer came back._")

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
            item = QListWidgetItem(QIcon(pix.scaled(152, 95, Qt.KeepAspectRatio, Qt.SmoothTransformation)),
                                   caption.split(":")[0])
            item.setData(Qt.UserRole, str(path))
            item.setData(Qt.UserRole + 1, caption)
            item.setToolTip(caption)
            self.strip.addItem(item)
        self.count.setText(str(self.strip.count()))
        if self.strip.count():
            self.strip.setCurrentRow(0)
        else:
            self.picture.show_file(None)
            self.caption.setText("")
        self.show()
        self.raise_()
        self.activateWindow()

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


def _card():
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(8)
    return f, lay
