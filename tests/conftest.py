import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper import settings as settings_module  # noqa: E402

STATUS = {400: "INVALID_ARGUMENT", 404: "NOT_FOUND", 429: "RESOURCE_EXHAUSTED", 503: "UNAVAILABLE"}


class Server:
    def __init__(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def respond(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, kind, data = server.handle(self.path, body, self.headers)
                data = data.encode() if isinstance(data, str) else data
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = respond

            def log_message(self, *args):
                return

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


class Site(Server):
    def __init__(self):
        self.pages, self.hits = {}, []
        super().__init__()

    def add(self, path, body, status=200, kind="text/html; charset=utf-8"):
        self.pages[path] = (status, kind, body)

    def handle(self, path, body, headers):
        self.hits.append(path)
        return self.pages.get(path, (404, "text/html", "<h1>Not found</h1>"))


class FakeGemini(Server):
    """Speaks the generateContent REST format. `plan` and `extract` decide the answers."""

    def __init__(self):
        self.calls, self.failures = [], []
        self.plan = lambda prompt: {"record": "person", "fields": [], "follow": []}
        self.extract = lambda prompt: {"rows": []}
        super().__init__()

    def handle(self, path, body, headers):
        request = json.loads(body)
        prompt = request["contents"][0]["parts"][0]["text"]
        schema = request["generationConfig"]["responseJsonSchema"]
        model = re.search(r"models/([^:]+):", path).group(1)
        self.calls.append(
            {"model": model, "prompt": prompt, "schema": schema, "key": headers.get("x-goog-api-key")}
        )
        for failure in self.failures:
            if failure["model"] in (model, "*") and failure["times"] > 0:
                failure["times"] -= 1
                error = {"code": failure["code"], "message": failure["message"], "status": STATUS[failure["code"]]}
                error["details"] = failure.get("details", [])
                return failure["code"], "application/json", json.dumps({"error": error})
        answer = self.extract(prompt) if "rows" in schema["properties"] else self.plan(prompt)
        finish = "MAX_TOKENS" if answer == "TRUNCATED" else "STOP"
        text = answer if isinstance(answer, str) else json.dumps(answer)
        candidate = {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish, "index": 0}
        return 200, "application/json", json.dumps({"candidates": [candidate], "modelVersion": model})

    def fail(self, model, code, message="failed", times=99, details=()):
        self.failures.append(
            {"model": model, "code": code, "message": message, "times": times, "details": list(details)}
        )


@pytest.fixture
def site():
    server = Site()
    yield server
    server.close()


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    server = FakeGemini()
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", server.url)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("GOOGLE_API_KEY", "key-one")
    monkeypatch.delenv("ONLINE_MODEL", raising=False)
    monkeypatch.setattr(settings_module, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr("scraper.llm._retry_delay", lambda text, attempt: 0.01)
    yield server
    server.close()
