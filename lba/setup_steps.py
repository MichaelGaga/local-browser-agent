"""First-run setup: everything the agent needs, fetched hands-off.

1. llama.cpp (the program that runs the model on your graphics card)
2. the Fara model files from Hugging Face (resumes if cut off)
3. Playwright's Chromium (the browser the agent drives)

Each step takes `progress(fraction, text)` and `cancelled()` callbacks so the
setup window can show a bar and a Cancel button.
"""

import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Callable, Optional

import requests

from .config import Config
from .paths import browsers_dir, llama_dir, models_dir

Progress = Callable[[float, str], None]
Cancelled = Callable[[], bool]

RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20"
# CUDA 12.4 build: works on any recent NVIDIA driver (the 13.x build needs a very new one).
LLAMA_ASSET = re.compile(r"^llama-b\d+-bin-win-cuda-12\.4-x64\.zip$")
CUDART_ASSET = "cudart-llama-bin-win-cuda-12.4-x64.zip"
UA = {"User-Agent": "local-browser-agent"}


class SetupError(RuntimeError):
    """Something went wrong in a way the user can act on; the message says how."""


# ---------- helpers ----------

def _gb(n: float) -> str:
    return f"{n / 1e9:.1f} GB"


def download(url: str, dest: Path, progress: Progress, cancelled: Cancelled, label: str) -> Path:
    """Streams url to dest, resuming a half-finished .part file."""
    if dest.exists():
        return dest
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = dict(UA)
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=True) as r:
        if r.status_code == 416:          # already complete
            part.rename(dest)
            return dest
        if r.status_code == 404:
            raise SetupError(f"{label} isn't at its usual address any more ({url}).")
        r.raise_for_status()
        if have and r.status_code != 206:  # server ignored the resume request
            have = 0
        total = have + int(r.headers.get("Content-Length", 0) or 0)
        mode = "ab" if have else "wb"
        done = have
        with open(part, mode) as f:
            for chunk in r.iter_content(chunk_size=4 << 20):
                if cancelled():
                    raise SetupError("Setup cancelled. It picks up where it left off next time.")
                f.write(chunk)
                done += len(chunk)
                if total:
                    progress(done / total, f"{label}: {_gb(done)} of {_gb(total)}")
    part.rename(dest)
    return dest


# ---------- checks ----------

def gpu_info() -> Optional[dict]:
    """Name and memory of the first NVIDIA card, or None if there isn't one."""
    try:
        out = _run_hidden(["nvidia-smi", "--query-gpu=name,memory.total,memory.used",
                           "--format=csv,noheader,nounits"])
    except Exception:
        return None
    first = out.strip().splitlines()[0]
    name, total, used = [x.strip() for x in first.split(",")]
    return {"name": name, "total_gb": float(total) / 1024, "used_gb": float(used) / 1024}


def _run_hidden(cmd, **kw) -> str:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.run(cmd, capture_output=True, text=True, check=True,
                          creationflags=flags, timeout=kw.pop("timeout", 20), **kw).stdout


# ---------- 1. llama.cpp ----------

def find_llama_server() -> Optional[Path]:
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    hits = sorted(llama_dir().rglob(name))
    return hits[-1] if hits else None


def install_llama(progress: Progress, cancelled: Cancelled) -> Path:
    found = find_llama_server()
    if found:
        return found
    if os.name != "nt":
        raise SetupError("Automatic llama.cpp download is for Windows. Put llama-server in "
                         f"{llama_dir()} and start again.")
    progress(0.0, "Looking up the latest llama.cpp build")
    answer = requests.get(RELEASES_API, headers=UA, timeout=30)
    if not answer.ok:
        raise SetupError("GitHub didn't answer just now, so llama.cpp couldn't be downloaded. Try again in a while.")
    releases = answer.json()
    for rel in releases:
        assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
        main = next((n for n in assets if LLAMA_ASSET.match(n)), None)
        if main and CUDART_ASSET in assets:
            break
    else:
        raise SetupError("Couldn't find a Windows CUDA build of llama.cpp on GitHub.")
    target = llama_dir() / rel["tag_name"]
    target.mkdir(parents=True, exist_ok=True)
    for name in (main, CUDART_ASSET):
        z = download(assets[name], llama_dir() / name, progress, cancelled, "llama.cpp")
        with zipfile.ZipFile(z) as zf:
            zf.extractall(target)
        z.unlink()
    found = find_llama_server()
    if not found:
        raise SetupError("llama.cpp downloaded, but llama-server.exe wasn't inside it.")
    return found


# ---------- 2. model ----------

def model_files(cfg: Config) -> tuple[Path, Path]:
    m = cfg.model_choice
    return models_dir() / m.file, models_dir() / m.mmproj


def install_model(cfg: Config, progress: Progress, cancelled: Cancelled) -> tuple[Path, Path]:
    m = cfg.model_choice
    model_url, mmproj_url = m.urls()
    model_path, mmproj_path = model_files(cfg)
    free = shutil.disk_usage(models_dir()).free
    if not model_path.exists() and free < m.size_gb * 1e9 * 1.1:
        raise SetupError(f"Not enough disk space: the model needs about {m.size_gb:.0f} GB "
                         f"and {models_dir().anchor} has {_gb(free)} free.")
    download(mmproj_url, mmproj_path, progress, cancelled, "Vision part")
    download(model_url, model_path, progress, cancelled, f"Model ({m.label})")
    return model_path, mmproj_path


# ---------- 3. browser ----------

def browser_installed() -> bool:
    return any(browsers_dir().glob("chromium-*"))


def install_browser(progress: Progress, cancelled: Cancelled) -> None:
    if browser_installed():
        return
    from playwright._impl._driver import compute_driver_executable, get_driver_env
    node, cli = compute_driver_executable()
    env = get_driver_env()
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_dir())
    progress(0.0, "Getting the agent's browser (about 150 MB)")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen([node, cli, "install", "chromium"], env=env, creationflags=flags,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in proc.stdout:
        if cancelled():
            proc.kill()
            raise SetupError("Setup cancelled.")
        pct = re.search(r"(\d+)%", line)
        if pct:
            progress(int(pct.group(1)) / 100, "Getting the agent's browser")
    if proc.wait() != 0 or not browser_installed():
        raise SetupError("The browser download didn't finish. Check your internet and press Try again.")


def everything_ready(cfg: Config) -> bool:
    if cfg.server_mode == "remote":          # the model lives on the other PC
        return browser_installed()
    model_path, mmproj_path = model_files(cfg)
    return bool(find_llama_server()) and model_path.exists() and mmproj_path.exists() and browser_installed()


def run_all(cfg: Config, progress: Progress, cancelled: Cancelled) -> None:
    """The whole setup. Each part is skipped if it's already there."""
    def part(i, n):
        return lambda f, t: progress((i + f) / n, t)
    if cfg.server_mode == "remote":          # only the browser is needed on this PC
        install_browser(progress, cancelled)
        progress(1.0, "All set")
        return
    if not gpu_info():                       # say so now, not after a 9 GB download
        raise SetupError("This PC has no NVIDIA graphics card that answers, and the model needs one. In Settings, "
                         "pick On another PC on my network.")
    install_llama(part(0, 3), cancelled)
    install_model(cfg, part(1, 3), cancelled)
    install_browser(part(2, 3), cancelled)
    progress(1.0, "All set")
