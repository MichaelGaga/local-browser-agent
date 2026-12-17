"""Where the app keeps its files. Everything lives in one folder you can delete to start over."""

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("LBA_HOME")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Local Browser Agent"
    else:
        base = Path.home() / ".local-browser-agent"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def leads_dir() -> Path:
    """Where batch leads spreadsheets go: Documents/Local Browser Agent leads, easy to find."""
    if os.environ.get("LBA_HOME"):
        return _sub("leads")
    docs = Path.home() / "Documents"
    p = (docs if docs.is_dir() else data_dir()) / "Local Browser Agent leads"
    p.mkdir(parents=True, exist_ok=True)
    return p


def llama_dir() -> Path:
    """llama.cpp server program (downloaded on first run)."""
    return _sub("llama")


def models_dir() -> Path:
    return _sub("models")


def browsers_dir() -> Path:
    """Playwright's own Chromium, kept apart from your normal Chrome."""
    return _sub("browsers")


def profile_dir() -> Path:
    """The agent's browser profile. Sign in to a site here once and it stays signed in."""
    return _sub("browser_profile")


def chrome_profile_dir() -> Path:
    """The agent's profile when it uses your installed Chrome. Kept apart from your own
    Chrome profile, so your normal browsing is never touched."""
    return _sub("chrome_profile")


def find_chrome() -> str:
    """Path to Google Chrome if it's installed on this PC, else ""."""
    if os.name == "nt":
        spots = [os.environ.get(v, "") for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        tail = Path("Google") / "Chrome" / "Application" / "chrome.exe"
    elif sys.platform == "darwin":
        spots, tail = ["/Applications"], Path("Google Chrome.app/Contents/MacOS/Google Chrome")
    else:
        spots, tail = ["/opt/google/chrome", "/usr/bin"], Path("google-chrome")
    for s in spots:
        if s and (Path(s) / tail).exists():
            return str(Path(s) / tail)
    return ""


def runs_dir() -> Path:
    """One folder per job: every screenshot and step, so you can see what it did."""
    return _sub("runs")


def config_path() -> Path:
    return data_dir() / "config.json"


def log_path() -> Path:
    return data_dir() / "agent.log"


def resource(name: str) -> Path:
    """A file shipped with the app (works from source and from the exe)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "assets" / name
