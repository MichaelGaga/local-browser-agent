"""Uses a model running on another PC on your network (Ollama or llama.cpp).

The laptop runs the agent and its browser; the PC with the graphics card only
answers "what should I do next?" for each screenshot. Nothing is installed on
that PC by this app: if Ollama doesn't have the model yet, the app asks Ollama
to download it, then makes a copy called "fara-agent" with the settings Fara needs.
"""

import base64
import io
import json
import re
from typing import Callable, Optional

import requests

from .config import OLLAMA_AGENT_NAME, Config

OLLAMA_PORT = 11434
AGENT_CONTEXT = 32768    # Fara needs at least 15000

Status = Callable[[str], None]
Progress = Callable[[float, str], None]


class RemoteError(RuntimeError):
    pass


def normalize(address: str) -> str:
    """'10.0.0.20' -> 'http://10.0.0.20:11434'. Keeps a port or http(s):// you typed."""
    a = (address or "").strip().rstrip("/")
    if not a:
        raise RemoteError("Type the address of the PC with the graphics card, e.g. 10.0.0.20")
    a = re.sub(r"/(v1|api)$", "", a)
    if not re.match(r"^https?://", a):
        a = "http://" + a
    host = a.split("://", 1)[1]
    if ":" not in host.split("/")[0]:
        a += f":{OLLAMA_PORT}"
    return a


def short(base: str) -> str:
    return base.split("://", 1)[1]


def _not_reachable(base: str) -> RemoteError:
    return RemoteError(
        f"Couldn't reach {short(base)}. On the PC with the graphics card, check that it's on, "
        "that Ollama is running, and that \"Expose Ollama to the network\" is on in Ollama's "
        "settings (or OLLAMA_HOST is set to 0.0.0.0). Windows Firewall may also need to allow "
        f"port {base.rsplit(':', 1)[-1]}.")


def detect(base: str) -> str:
    """Returns 'ollama' or 'openai' (llama.cpp's llama-server and similar)."""
    try:
        r = requests.get(base + "/api/version", timeout=5)
        if r.ok and "version" in r.json():
            return "ollama"
    except (requests.RequestException, ValueError):
        pass
    try:
        r = requests.get(base + "/v1/models", timeout=5)
        if r.ok:
            return "openai"
    except requests.RequestException:
        pass
    raise _not_reachable(base)


def ollama_version(base: str) -> str:
    try:
        return requests.get(base + "/api/version", timeout=5).json().get("version", "?")
    except Exception:
        return "?"


def list_models(base: str, kind: str) -> list[str]:
    try:
        if kind == "ollama":
            return [m["name"] for m in requests.get(base + "/api/tags", timeout=10).json().get("models", [])]
        return [m["id"] for m in requests.get(base + "/v1/models", timeout=10).json().get("data", [])]
    except (requests.RequestException, ValueError, KeyError):
        raise _not_reachable(base)


def _has(models: list[str], name: str) -> bool:
    want = name if ":" in name.split("/")[-1] else name + ":latest"
    return any(m == name or m == want for m in models)


def pull(base: str, name: str, progress: Progress, cancelled: Callable[[], bool]) -> None:
    """Asks Ollama on the other PC to download a model, showing progress here."""
    parts: dict[str, list[int]] = {}
    try:
        with requests.post(base + "/api/pull", json={"model": name, "stream": True},
                           stream=True, timeout=(10, 600)) as r:
            for line in r.iter_lines():
                if cancelled():
                    raise RemoteError("Download cancelled. Ollama may keep going on the other PC.")
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("error"):
                    raise RemoteError(f"Ollama couldn't download {name}: {msg['error']}")
                if msg.get("total"):
                    parts[msg.get("digest", "x")] = [msg.get("completed", 0), msg["total"]]
                done = sum(p[0] for p in parts.values())
                total = sum(p[1] for p in parts.values()) or 1
                gb = total / 1e9
                progress(min(done / total, 1.0),
                         f"The other PC is downloading the model ({done / 1e9:.1f} of {gb:.1f} GB)")
                if msg.get("status") == "success":
                    return
    except requests.RequestException:
        raise _not_reachable(base)
    raise RemoteError("Ollama stopped the download before it finished. Press Try again.")


def make_agent_copy(base: str, source: str) -> None:
    """A copy of the model with 32K working memory and temperature 0, named fara-agent."""
    body = {"model": OLLAMA_AGENT_NAME, "from": source, "stream": False,
            "parameters": {"num_ctx": AGENT_CONTEXT, "temperature": 0}}
    try:
        r = requests.post(base + "/api/create", json=body, timeout=600)
    except requests.RequestException:
        raise _not_reachable(base)
    if not r.ok:
        raise RemoteError(f"Ollama couldn't set up {OLLAMA_AGENT_NAME}: {r.text[:300]}")


def _test_picture() -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (220, 20, 20)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def reply_text(message: dict) -> str:
    """The model's words, wherever the server put them."""
    parts = [message.get(k) or "" for k in ("reasoning_content", "reasoning", "content")]
    return "\n".join(p for p in parts if p).strip()


def can_see(base: str, model: str) -> tuple[bool, str]:
    """Sends a plain red square and asks its colour. The agent works from screenshots,
    so a model that can't see is no use. This also loads the model on the other PC."""
    body = {"model": model, "temperature": 0, "max_tokens": 400, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": _test_picture()}},
        {"type": "text", "text": "What colour is this picture? Answer with one word."}]}]}
    try:
        r = requests.post(base + "/v1/chat/completions", json=body, timeout=600)
    except requests.RequestException:
        raise _not_reachable(base)
    if not r.ok:
        return False, r.text[:300]
    try:
        text = reply_text(r.json()["choices"][0]["message"])
    except (ValueError, KeyError, IndexError):
        return False, r.text[:300]
    return "red" in text.lower(), text[:200]


def vram_gb(base: str, model: str) -> Optional[float]:
    """How much graphics memory the model is using on the other PC (Ollama only)."""
    try:
        for m in requests.get(base + "/api/ps", timeout=5).json().get("models", []):
            if _has([m.get("name", "")], model) or m.get("name", "").startswith(model):
                return m.get("size_vram", 0) / 1024 ** 3
    except Exception:
        pass
    return None


CANT_SEE = (
    "The model on {addr} answered, but it can't see pictures, and the agent works from "
    "screenshots. Ollama may not handle Fara 1.5's vision part yet ({detail}). "
    "Fix: on that PC, open this app, go to Settings, pick \"On this PC\" and tick "
    "\"Share this PC's model on my network\". Then on this laptop use the address it shows "
    "(it ends in :5077).")


class RemoteServer:
    """Same shape as LlamaServer, so the window treats both alike."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.base = ""
        self.kind = ""
        self.model = ""
        self.used_gb: Optional[float] = None
        self._ready = False

    def endpoint_config(self) -> dict:
        return {"model": self.model, "base_url": self.base + "/v1", "api_key": "not-needed"}

    def start(self, status: Status = lambda s: None,
              progress: Optional[Progress] = None, cancelled: Callable[[], bool] = lambda: False) -> Optional[float]:
        self.base = normalize(self.cfg.server_address)
        status(f"Connecting to {short(self.base)}")
        self.kind = detect(self.base)
        models = list_models(self.base, self.kind)
        if self.kind == "ollama":
            source = self.cfg.remote_model.strip()
            if not _has(models, OLLAMA_AGENT_NAME):
                if not _has(models, source):
                    pull(self.base, source, progress or (lambda f, t: status(t)), cancelled)
                status("Setting up fara-agent on the other PC")
                make_agent_copy(self.base, source)
            self.model = OLLAMA_AGENT_NAME
        else:
            if not models:
                raise RemoteError(f"{short(self.base)} answered but has no model loaded.")
            self.model = models[0]
        status(f"Loading the model on {short(self.base)} and checking it can see")
        ok, detail = can_see(self.base, self.model)
        if not ok:
            raise RemoteError(CANT_SEE.format(addr=short(self.base), detail=detail or "no reply"))
        self.used_gb = vram_gb(self.base, self.model) if self.kind == "ollama" else None
        self._ready = True
        return self.used_gb

    def running(self) -> bool:
        return self._ready

    def stop(self) -> None:
        self._ready = False      # the other PC keeps its model; Ollama unloads it when idle
