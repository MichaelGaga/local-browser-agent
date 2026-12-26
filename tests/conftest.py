import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LBA_HOME", tempfile.mkdtemp(prefix="lba-test-"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _windows_fall_silent():
    """A window left over from one test must not go on marking the guide's tips as seen during the next."""
    yield
    from PySide6.QtWidgets import QApplication
    for w in QApplication.topLevelWidgets() if QApplication.instance() else []:
        if hasattr(w, "guide"):
            w.guide.timer.stop()
