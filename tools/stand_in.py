"""A stand-in for the PC with the model: answers like a llama.cpp server that runs Fara."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable


def call(thought, **args):
    return thought + "\n<tool_call>\n" + json.dumps({"name": "computer_use", "arguments": args}) + "\n</tool_call>"


def serve(reply: Callable[[list], str], port: int = 0) -> ThreadingHTTPServer:
    """Starts one. reply(messages) gives the model's next words; the check that it can see is answered here."""

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, code=200):
            out = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            self._send({"data": [{"id": "Fara1.5-9B"}]} if self.path == "/v1/models" else {},
                       200 if "v1" in self.path else 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text = "Red" if "What colour" in json.dumps(body) else reply(body["messages"])
            self._send({"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": text}}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

    srv = ThreadingHTTPServer(("127.0.0.1", port), Model)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
