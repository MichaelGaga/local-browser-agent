"""Download resume, llama.cpp file picking, and the memory-cap logic."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from lba import server as srv_mod
from lba import setup_steps
from lba.config import Config


def test_llama_asset_names_match_current_release():
    # Names as listed on the llama.cpp releases page, 3-Dec-2026.
    assert setup_steps.LLAMA_ASSET.match("llama-b12939-bin-win-cuda-12.4-x64.zip")
    assert not setup_steps.LLAMA_ASSET.match("llama-b12939-bin-win-cuda-13.5-x64.zip")
    assert not setup_steps.LLAMA_ASSET.match("llama-b12939-bin-win-vulkan-x64.zip")
    assert setup_steps.CUDART_ASSET == "cudart-llama-bin-win-cuda-12.4-x64.zip"


def test_download_resumes(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    payload = bytes(range(256)) * 40000          # ~10 MB
    (src / "model.gguf").write_bytes(payload)
    handler = partial(RangeHandler, directory=str(src))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    dest = tmp_path / "out" / "model.gguf"
    dest.parent.mkdir()
    # Half-finished earlier download.
    (dest.parent / "model.gguf.part").write_bytes(payload[:3_000_000])
    seen = []
    setup_steps.download(f"http://127.0.0.1:{httpd.server_port}/model.gguf", dest,
                         lambda f, t: seen.append(f), lambda: False, "Model")
    assert dest.read_bytes() == payload
    assert RangeHandler.last_range == "bytes=3000000-"
    assert seen and seen[-1] == 1.0
    httpd.shutdown()


class RangeHandler(SimpleHTTPRequestHandler):
    last_range = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        RangeHandler.last_range = rng
        if not rng:
            return super().do_GET()
        data = open(self.translate_path(self.path), "rb").read()
        start = int(rng.split("=")[1].rstrip("-"))
        body = data[start:]
        self.send_response(206)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.end_headers()
        self.wfile.write(body)


def test_server_shrinks_context_to_stay_under_cap(monkeypatch):
    cfg = Config(vram_cap_gb=12, context=32768)
    s = srv_mod.LlamaServer(cfg)
    launched = []
    usage = {32768: 13.1, 16384: 10.4}
    monkeypatch.setattr(srv_mod, "gpu_info", lambda: {"name": "4090", "total_gb": 24, "used_gb": 1.0})
    monkeypatch.setattr(s, "_launch", lambda ctx, status: launched.append(ctx))
    monkeypatch.setattr(s, "measure_gb", lambda: usage[launched[-1]])
    monkeypatch.setattr(s, "stop", lambda: None)
    monkeypatch.setattr(srv_mod.time, "sleep", lambda x: None)
    used = s.start()
    assert launched == [32768, 16384]
    assert used == 10.4 and s.context == 16384


def test_server_command_keeps_reply_raw(monkeypatch, tmp_path):
    exe = tmp_path / "llama-server.exe"
    exe.write_text("")
    monkeypatch.setattr(srv_mod, "find_llama_server", lambda: exe)
    cmd = srv_mod.LlamaServer(Config()).command(32768)
    assert cmd[cmd.index("--reasoning-format") + 1] == "none"
    assert cmd[cmd.index("-c") + 1] == "32768"
    assert "Fara1.5-9B-Q6_K.gguf" in cmd[cmd.index("-m") + 1]
    assert "mmproj-Fara1.5-9B-f16.gguf" in cmd[cmd.index("--mmproj") + 1]
