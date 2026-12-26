"""Runs the model in the background with llama.cpp and keeps it under the memory cap.

The server is started hidden (no console window) and stopped when the app closes.
Memory is measured as "card memory used now minus before the model loaded",
because Windows often won't report memory per program.
"""

import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional

import requests

from .config import Config
from .paths import data_dir
from .setup_steps import find_llama_server, gpu_info, model_files

MIN_CONTEXT = 16384   # Fara needs at least 15000


class ServerError(RuntimeError):
    pass


class LlamaServer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.proc: Optional[subprocess.Popen] = None
        self.baseline_gb = 0.0
        self.context = cfg.context
        self.used_gb: Optional[float] = None
        self._closed = False

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.cfg.port}/v1"

    def endpoint_config(self) -> dict:
        return {"model": self.cfg.model_choice.api_name, "base_url": self.base_url,
                "api_key": "not-needed"}

    def command(self, context: int) -> list[str]:
        exe = find_llama_server()
        if not exe:
            raise ServerError("llama.cpp isn't installed yet. Run setup first.")
        model, mmproj = model_files(self.cfg)
        return [
            str(exe), "-m", str(model), "--mmproj", str(mmproj),
            "-ngl", "999",                      # whole model on the graphics card
            "-c", str(context), "-np", "1",     # one job at a time, full context for it
            "--host", "0.0.0.0" if self.cfg.share_on_network else "127.0.0.1",
            "--port", str(self.cfg.port),
            "--alias", self.cfg.model_choice.api_name,
            "--reasoning-format", "none",       # keep the model's reply exactly as written; Fara parses it
            "--temp", "0",
            "--log-file", str(data_dir() / "llama-server.log"),
        ]

    def _launch(self, context: int, status: Callable[[str], None]) -> None:
        if self._closed:
            raise ServerError("Stopped.")
        cmd = self.command(context)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, creationflags=flags, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, cwd=str(Path(cmd[0]).parent))
        status("Loading the model onto your graphics card")
        deadline = time.time() + 300
        while time.time() < deadline:
            if self._closed or self.proc is None:
                raise ServerError("Stopped.")
            if self.proc.poll() is not None:
                raise ServerError("The model stopped while loading. The last lines of "
                                  f"{data_dir() / 'llama-server.log'} say why.")
            try:
                if requests.get(f"http://127.0.0.1:{self.cfg.port}/health", timeout=2).status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(1)
        self._kill()
        raise ServerError("The model took over 5 minutes to load, so I stopped it.")

    def measure_gb(self) -> Optional[float]:
        g = gpu_info()
        if not g:
            return None
        return max(0.0, g["used_gb"] - self.baseline_gb)

    def start(self, status: Callable[[str], None] = lambda s: None) -> float:
        """Starts the server and shrinks its working memory if it goes over the cap.
        Returns the GB the model is using."""
        if self.running():
            return self.used_gb or 0.0
        g = gpu_info()
        if not g:
            raise ServerError("No NVIDIA graphics card found (nvidia-smi didn't answer).")
        self.baseline_gb = g["used_gb"]
        context = self.cfg.context
        while True:
            self._launch(context, status)
            time.sleep(2)
            used = self.measure_gb() or 0.0
            if used <= self.cfg.vram_cap_gb or context <= MIN_CONTEXT:
                break
            status(f"Using {used:.1f} GB, over your {self.cfg.vram_cap_gb:.0f} GB cap. "
                   "Restarting with less working memory")
            self._kill()
            context = max(MIN_CONTEXT, context // 2)
        self.context, self.used_gb = context, used
        if used > self.cfg.vram_cap_gb:
            status(f"Model uses {used:.1f} GB, over your {self.cfg.vram_cap_gb:.0f} GB cap. "
                   "Pick the lighter model in Settings.")
        return used

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def shared_address(self) -> str:
        """What to type on the laptop when this PC shares its model."""
        return f"{lan_ip()}:{self.cfg.port}"

    def stop(self) -> None:
        """For good: a load that's still going on won't start it again."""
        self._closed = True
        self._kill()

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def lan_ip() -> str:
    """This PC's address on the home network (e.g. 10.0.0.20). Sends nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()
