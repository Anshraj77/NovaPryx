import hmac
import json
import os
import signal
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.error import URLError
from urllib.request import Request, urlopen

MODEL = "smollm2:135m-instruct-q4_0"
UPSTREAM = "http://127.0.0.1:11434"
TOKEN = os.environ["NOVAPRYX_MODEL_TOKEN"]
INFERENCE = Lock()


class Relay(BaseHTTPRequestHandler):
    def respond(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, code):
        self.respond(status, json.dumps({"error": code}).encode())

    def authorized(self):
        return hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), f"Bearer {TOKEN}".encode()
        )

    def upstream(self, path, body=None, timeout=25):
        request = Request(UPSTREAM + path, data=body, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=timeout) as reply:
            return reply.read(131072)

    def stream_chat(self, body):
        request = Request(UPSTREAM + "/api/chat", data=body, headers={"Content-Type": "application/json"})
        try:
            reply = urlopen(request, timeout=25)
        except OSError:
            return self.error(503, "model_unavailable")
        with reply:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                remaining = 131072
                while remaining > 0:
                    line = reply.readline(min(remaining, 16384))
                    if not line or not line.endswith(b"\n"):
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
                    remaining -= len(line)
            except OSError:
                # A truncated stream closes without a completion event.
                return

    def do_GET(self):
        if self.path == "/health/ready":
            try:
                models = json.loads(self.upstream("/api/tags", timeout=3))["models"]
                if any(model.get("name") == MODEL for model in models):
                    return self.respond(200, b'{"status":"ready"}')
            except (OSError, ValueError, KeyError):
                pass
            return self.error(503, "model_unavailable")
        if self.path != "/api/tags":
            return self.error(404, "not_found")
        if not self.authorized():
            return self.error(401, "authentication_required")
        try:
            self.respond(200, self.upstream(self.path))
        except OSError:
            self.error(503, "model_unavailable")

    def do_POST(self):
        if self.path not in {"/api/show", "/api/chat"}:
            return self.error(404, "not_found")
        if not self.authorized():
            return self.error(401, "authentication_required")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.error(413, "request_too_large")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or payload.get("model", payload.get("name")) != MODEL:
                return self.error(400, "unsupported_model")
            if self.path == "/api/show":
                body = {"model": MODEL, "name": MODEL}
            else:
                if payload.get("tools"):
                    return self.error(400, "tools_not_supported")
                limit = payload.get("options", {}).get("num_predict", 32)
                body = {
                    "model": MODEL,
                    "messages": payload["messages"],
                    "stream": payload.get("stream") is True,
                    "keep_alive": "3m",
                    "options": {"num_ctx": 1024, "num_predict": max(1, min(32, int(limit))),
                                "temperature": 0},
                }
                if "format" in payload:
                    body["format"] = payload["format"]
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.error(400, "invalid_request")
        if not INFERENCE.acquire(blocking=False):
            return self.error(503, "model_busy")
        try:
            encoded = json.dumps(body).encode()
            if body.get("stream"):
                self.stream_chat(encoded)
            else:
                self.respond(200, self.upstream(self.path, encoded))
        except (URLError, OSError):
            self.error(503, "model_unavailable")
        finally:
            INFERENCE.release()

    def log_message(self, *_args):
        pass


def stop(_signal, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    if len(TOKEN) < 32:
        raise SystemExit("Set a strong NOVAPRYX_MODEL_TOKEN.")
    signal.signal(signal.SIGTERM, stop)
    ollama = subprocess.Popen(["ollama", "serve"])
    try:
        with ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Relay) as server:
            server.serve_forever()
    finally:
        ollama.terminate()
        ollama.wait(timeout=10)
