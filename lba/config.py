"""Settings, saved to config.json. Defaults are the setup agreed on 16-Dec-2026."""

import json
import logging
import os
from dataclasses import asdict, dataclass, field

from .paths import config_path

log = logging.getLogger(__name__)
HF = "https://huggingface.co/{repo}/resolve/main/{file}"


@dataclass
class ModelChoice:
    key: str
    label: str
    repo: str
    file: str
    mmproj: str
    size_gb: float          # model + vision part, for the download screen
    api_name: str           # the name the agent asks the server for

    def urls(self):
        return HF.format(repo=self.repo, file=self.file), HF.format(repo=self.repo, file=self.mmproj)


MODELS = {
    "9b-q6": ModelChoice(
        key="9b-q6", label="Fara 1.5 9B, 6-bit (recommended)",
        repo="bartowski/Fara1.5-9B-GGUF", file="Fara1.5-9B-Q6_K.gguf",
        mmproj="mmproj-Fara1.5-9B-f16.gguf", size_gb=8.6, api_name="Fara1.5-9B"),
    "9b-q4": ModelChoice(
        key="9b-q4", label="Fara 1.5 9B, 4-bit (lighter)",
        repo="bartowski/Fara1.5-9B-GGUF", file="Fara1.5-9B-Q4_K_M.gguf",
        mmproj="mmproj-Fara1.5-9B-f16.gguf", size_gb=6.8, api_name="Fara1.5-9B"),
    "4b-q6": ModelChoice(
        key="4b-q6", label="Fara 1.5 4B, 6-bit (fastest)",
        repo="bartowski/Fara1.5-4B-GGUF", file="Fara1.5-4B-Q6_K.gguf",
        mmproj="mmproj-Fara1.5-4B-f16.gguf", size_gb=4.2, api_name="Fara1.5-4B"),
}


# The Ollama name for the same model as "9b-q6", pulled straight from Hugging Face.
OLLAMA_PULL_NAME = "hf.co/bartowski/Fara1.5-9B-GGUF:Q6_K"
# A copy of it that the app makes on the Ollama PC with the settings Fara needs
# (32K working memory, temperature 0). Ollama's default working memory is too small.
OLLAMA_AGENT_NAME = "fara-agent"


@dataclass
class Config:
    # Where the model runs: "local" (this PC, built-in llama.cpp), "remote" (another PC
    # on the network, Ollama or llama.cpp), or "" (not chosen yet; the app asks).
    server_mode: str = ""
    server_address: str = ""                 # e.g. 10.0.0.20 (Ollama's port 11434 is assumed)
    remote_model: str = OLLAMA_PULL_NAME     # what to pull on that PC
    share_on_network: bool = False           # "local" only: let other PCs use this PC's model
    model: str = "9b-q6"
    vram_cap_gb: float = 12.0        # the model is kept under this
    context: int = 32768             # Fara needs at least 15000; shrunk automatically to stay under the cap
    port: int = 5077
    start_page: str = "https://www.bing.com/"
    browser_window: bool = False     # the browser shows inside the app; True also shows its real window
    page_zoom: float = 1.0           # page zoom in the browser, like Ctrl+ in Chrome (1.0 = 100%)
    direct_view: bool = True         # Windows: draw Chrome itself in the pane (no lag), not a live picture
    max_steps: int = 40
    guide_done: list = field(default_factory=list)
    saved_jobs: list = field(default_factory=list)   # [{"title": ..., "text": ...}] jobs he saved himself

    @property
    def model_choice(self) -> ModelChoice:
        return MODELS.get(self.model, MODELS["9b-q6"])

    def save(self):
        """Written beside the old one, then swapped in, so a crash or a full disk can't leave half a file."""
        new = config_path().with_suffix(".new")
        try:
            new.write_text(json.dumps(asdict(self), indent=2))
            os.replace(new, config_path())
        except OSError:
            log.exception("The settings couldn't be saved")

    @classmethod
    def load(cls) -> "Config":
        try:
            data = json.loads(config_path().read_text())
            known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**known)
        except FileNotFoundError:
            return cls()
        except Exception:
            log.exception("The settings file can't be read, so it's kept as config.damaged.json")
            try:
                os.replace(config_path(), config_path().with_suffix(".damaged.json"))
            except OSError:
                pass
            return cls()
