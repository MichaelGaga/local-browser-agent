"""Checks GitHub for a newer Local Browser Agent and updates this copy in place.

The same idea as FileBox's updater. The code's own repo is private, so new versions are read from the
public installers repo.
Installed copy: downloads the new Setup exe, runs it silently into the same folder once the app has closed,
then opens it again. Unzipped copy: downloads the new zip and copies it over this folder instead.
Settings and progress live in their own folder, so they are kept. Nothing is installed until Update now is pressed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .about import VERSION

APP, EXE = "Local Browser Agent", "Local Browser Agent.exe"
REPO, TAG = "MichaelGaga/app-installers", "local-browser-agent"
SETUP, ZIP = "Local-Browser-Agent-Setup", "Local-Browser-Agent-Windows"   # how the downloads' names start
API = f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
PAGE = f"https://github.com/{REPO}/releases/tag/{TAG}"


@dataclass
class Release:
    version: str
    url: str            # download address of the file this copy needs
    size: int           # expected size in bytes, checked after download
    sha256: str = ""    # GitHub's fingerprint of the file, checked after download
    page: str = PAGE


def app_dir() -> Path:
    return Path(sys.executable).resolve().parent


def is_installed() -> bool:
    """True when the Setup exe put this copy here (it leaves an uninstaller beside the app)."""
    return any((app_dir() / f).exists() for f in ("unins000.exe", "installed.txt"))


def can_update() -> bool:
    """A copy run from source, or a build with no matching download, opens the download page instead."""
    return bool(getattr(sys, "frozen", False)) and (is_installed() or bool(ZIP))


def parse_version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(latest: str, current: str = VERSION) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a and b and a > b)


def read_release(data: dict, installed: bool | None = None) -> Release | None:
    """Pick out the version and the right download from GitHub's answer."""
    version = parse_version(data.get("name", ""))
    if not version:
        return None
    installed = is_installed() if installed is None else installed
    start, end = (SETUP, ".exe") if installed or not ZIP else (ZIP, ".zip")
    for a in data.get("assets", []):
        name, url = str(a.get("name", "")), str(a.get("browser_download_url", ""))
        if name.startswith(start) and name.endswith(end) and url.startswith(DOWNLOADS):
            digest = str(a.get("digest") or "")
            return Release(".".join(map(str, version)), url, int(a.get("size", 0)),
                           digest[7:].lower() if digest.startswith("sha256:") else "")
    return None


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": APP.replace(" ", "-") + "-updater",
                                               "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - fixed https addresses


def check(timeout: float = 8.0) -> Release | None:
    """The newest release on GitHub, or None if it can't be reached. Raises nothing."""
    try:
        with _open(API, timeout) as r:
            return read_release(json.load(r))
    except Exception:  # noqa: BLE001 - offline, no release yet, rate limit: just say nothing
        return None


def download(rel: Release, dest: Path, progress: Callable[[int], None] = lambda pct: None) -> Path:
    """Download the release's file to dest, reporting 0-100. Checks its size and fingerprint match GitHub's."""
    done, sha = 0, hashlib.sha256()
    with _open(rel.url, 30) as r, open(dest, "wb") as f:
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            sha.update(chunk)
            done += len(chunk)
            if rel.size:
                progress(min(99, done * 100 // rel.size))
    if (rel.size and done != rel.size) or (rel.sha256 and sha.hexdigest() != rel.sha256):
        dest.unlink(missing_ok=True)
        raise OSError("The download didn't arrive whole.")
    progress(100)
    return dest


def _script(work: Path, folder: Path, pid: int, install: list[str]) -> str:
    """Batch file: wait for the app to close, run the install lines, open the app again, tidy up."""
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "set tries=0",
        ":wait",
        f'tasklist /fi "PID eq {pid}" /nh 2>nul | find "{pid}" >nul',
        "if errorlevel 1 goto closed",
        "set /a tries+=1",
        "if %tries% geq 90 goto closed",
        "ping -n 2 127.0.0.1 >nul",
        "goto wait",
        ":closed",
        *install,
        f'start "" "{_batch(folder / EXE)}"',
        f'(goto) 2>nul & rmdir /s /q "{_batch(work)}"',
        "",
    ]
    return "\r\n".join(lines)


def _batch(path: Path) -> str:
    return str(path).replace("%", "%%")


def _program_files_dirs() -> list[str]:
    return [os.path.normcase(os.environ[k]) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432") if os.environ.get(k)]


def installer_script(setup: Path, folder: Path, pid: int) -> str:
    """Installs silently into the same folder, over the old version."""
    everyone = any(os.path.normcase(str(folder)).startswith(p) for p in _program_files_dirs())
    return _script(setup.parent, folder, pid, [
        f'"{_batch(setup)}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART '
        f'{"/ALLUSERS" if everyone else "/CURRENTUSER"} /DIR="{_batch(folder)}"'])


def zip_script(new: Path, folder: Path, pid: int) -> str:
    """Copies the unzipped new version over the old one. Anything else in the folder is left alone."""
    quiet = "/R:30 /W:1 /NFL /NDL /NJH /NJS /NP >nul"
    return _script(new.parent, folder, pid, [
        f'robocopy "{_batch(new / "_internal")}" "{_batch(folder / "_internal")}" /MIR {quiet}',
        f'robocopy "{_batch(new)}" "{_batch(folder)}" /E /XD _internal {quiet}'])


def _unzip(zipped: Path) -> Path:
    """Unzips the download beside itself and returns the folder with the exe in it."""
    out = zipped.parent / "new"
    with zipfile.ZipFile(zipped) as z:
        z.extractall(out)
    zipped.unlink()
    exe = next(out.rglob(EXE), None)
    if exe is None or not (exe.parent / "_internal").is_dir():
        raise OSError("The download is missing the app.")
    inner = zipped.parent / "app"
    exe.parent.rename(inner)
    return inner


def prepare(rel: Release, progress: Callable[[int], None] = lambda pct: None) -> Path:
    """Download the update and write the batch file that finishes it. Returns the batch file."""
    work = Path(tempfile.mkdtemp(prefix=APP.replace(" ", "-") + "-update-"))
    if is_installed():
        setup = download(rel, work / "setup.exe", progress)
        text = installer_script(setup, app_dir(), os.getpid())
    else:
        text = zip_script(_unzip(download(rel, work / "app.zip", progress)), app_dir(), os.getpid())
    script = work / "update.cmd"
    script.write_text(text, encoding="utf-8", newline="")
    return script


def launch(script: Path) -> None:
    """Start the batch file on its own, so it carries on after the app closes."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    # The app that opens afterwards must start fresh, not as a child of this one.
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True,  # noqa: S603,S607
                     cwd=tempfile.gettempdir(), env=env)
