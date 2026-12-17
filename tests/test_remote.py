"""The 'another PC on my network' option, against a pretend Ollama server."""

import base64
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from lba import remote, setup_steps
from lba.config import OLLAMA_AGENT_NAME, OLLAMA_PULL_NAME, Config
from lba.server import LlamaServer


def fake_ollama(*, has_model=False, sees=True):
    state = {"models": [OLLAMA_PULL_NAME] if has_model else [], "pulled": [], "created": [], "chats": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            out = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            if self.path == "/api/version":
                return self._json({"version": "0.40.23"})
            if self.path == "/api/tags":
                return self._json({"models": [{"name": n} for n in state["models"]]})
            if self.path == "/api/ps":
                return self._json({"models": [{"name": OLLAMA_AGENT_NAME + ":latest", "size_vram": 9 * 1024 ** 3}]})
            self._json({}, 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/pull":
                state["pulled"].append(body["model"])
                self.send_response(200)
                self.end_headers()
                for done in (0, 4_000_000_000, 7_700_000_000):
                    self.wfile.write((json.dumps({"status": "pulling abc", "digest": "abc",
                                                  "total": 7_700_000_000, "completed": done}) + "\n").encode())
                self.wfile.write(b'{"status":"success"}\n')
                state["models"].append(body["model"])
                return
            if self.path == "/api/create":
                state["created"].append(body)
                state["models"].append(body["model"] + ":latest")
                return self._json({"status": "success"})
            if self.path == "/v1/chat/completions":
                state["chats"].append(body)
                url = body["messages"][0]["content"][0]["image_url"]["url"]
                img = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
                word = "Red" if sees and img.getpixel((5, 5))[0] > 200 else "I can't see images."
                # Ollama-style: the thinking comes back in its own field.
                return self._json({"choices": [{"message": {"role": "assistant", "content": "",
                                                            "reasoning": word}}]})
            self._json({}, 404)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state


def test_address_is_filled_in():
    assert remote.normalize("10.0.0.20") == "http://10.0.0.20:11434"
    assert remote.normalize(" 10.0.0.20:5077/ ") == "http://10.0.0.20:5077"
    assert remote.normalize("http://10.0.0.20:11434/v1") == "http://10.0.0.20:11434"
    with pytest.raises(remote.RemoteError):
        remote.normalize("")


def test_first_start_downloads_and_sets_up_fara_agent():
    srv, state = fake_ollama()
    cfg = Config(server_mode="remote", server_address=f"127.0.0.1:{srv.server_port}")
    s = remote.RemoteServer(cfg)
    seen = []
    used = s.start(lambda t: None, lambda f, t: seen.append((f, t)))
    assert state["pulled"] == [OLLAMA_PULL_NAME]
    assert state["created"][0]["from"] == OLLAMA_PULL_NAME
    assert state["created"][0]["model"] == OLLAMA_AGENT_NAME
    assert state["created"][0]["parameters"]["num_ctx"] >= 15000
    assert seen[-1][0] == 1.0 and "7.7 of 7.7 GB" in seen[-1][1]
    assert round(used) == 9
    assert s.endpoint_config() == {"model": OLLAMA_AGENT_NAME,
                                   "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "api_key": "not-needed"}
    # Second start: nothing downloaded again.
    remote.RemoteServer(cfg).start()
    assert state["pulled"] == [OLLAMA_PULL_NAME] and len(state["created"]) == 1
    srv.shutdown()


def test_model_that_cannot_see_is_refused_in_plain_words():
    srv, _ = fake_ollama(has_model=True, sees=False)
    cfg = Config(server_mode="remote", server_address=f"127.0.0.1:{srv.server_port}")
    with pytest.raises(remote.RemoteError) as e:
        remote.RemoteServer(cfg).start()
    assert "can't see pictures" in str(e.value) and "5077" in str(e.value)
    srv.shutdown()


def test_unreachable_pc_says_what_to_check():
    cfg = Config(server_mode="remote", server_address="127.0.0.1:1")
    with pytest.raises(remote.RemoteError) as e:
        remote.RemoteServer(cfg).start()
    assert "Expose Ollama to the network" in str(e.value)


def test_laptop_only_needs_the_browser(monkeypatch):
    called = []
    monkeypatch.setattr(setup_steps, "install_llama", lambda *a: called.append("llama"))
    monkeypatch.setattr(setup_steps, "install_model", lambda *a: called.append("model"))
    monkeypatch.setattr(setup_steps, "install_browser", lambda *a: called.append("browser"))
    setup_steps.run_all(Config(server_mode="remote"), lambda f, t: None, lambda: False)
    assert called == ["browser"]
    monkeypatch.setattr(setup_steps, "browser_installed", lambda: True)
    assert setup_steps.everything_ready(Config(server_mode="remote"))


def test_sharing_listens_on_the_network(monkeypatch, tmp_path):
    exe = tmp_path / "llama-server.exe"
    exe.write_text("")
    monkeypatch.setattr("lba.server.find_llama_server", lambda: exe)
    cmd = LlamaServer(Config(share_on_network=True)).command(32768)
    assert cmd[cmd.index("--host") + 1] == "0.0.0.0"
    cmd = LlamaServer(Config()).command(32768)
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
