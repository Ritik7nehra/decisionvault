"""A stand-in for Jira on this machine. It keeps issues in memory and speaks only what jira.py uses.

It can be told to misbehave, and can be run by hand:

    python tests/fake_jira.py --port 8768
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

EMAIL = "dev@example.com"
TOKEN = "stand-in-token"  # not a secret: it opens nothing but this file's server


class FakeJira:
    def __init__(self, port: int = 0) -> None:
        self.issues: list[dict] = []
        self.requests: list[tuple[str, str]] = []
        # None, "refuse", "lose_answer" (create, then fail) or "hang" (create, then stall).
        self.create_mode: str | None = None
        self.search_lags = False  # new issues are not in search results yet
        self.hang_seconds = 60.0
        self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> FakeJira:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _search(self, jql: str) -> list[dict]:
        if self.search_lags:
            return []
        project = re.search(r'project = "([^"]*)"', jql).group(1)
        label = re.search(r'labels = "([^"]*)"', jql)
        words = re.search(r'text ~ "([^"]*)"', jql)
        found = [
            issue for issue in self.issues
            if issue["project"] == project
            and (label is None or label.group(1) in issue["labels"])
            and (words is None or any(
                word.lower() in issue["summary"].lower() for word in words.group(1).split()
            ))
        ]
        return found[::-1]

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        jira = self
        expected = "Basic " + base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                pass

            def reply(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                if status == 302:
                    self.send_header("Location", "/elsewhere")
                self.end_headers()
                self.wfile.write(data)

            def allowed(self) -> bool:
                jira.requests.append((self.command, self.path))
                if self.headers.get("Authorization") == expected:
                    return True
                self.reply(401, {})
                return False

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if url.path == "/redirect":
                    jira.requests.append(("GET", self.path))
                    return self.reply(302, {})
                if not self.allowed():
                    return None
                if url.path != "/rest/api/3/search/jql":
                    return self.reply(404, {})
                query = parse_qs(url.query)
                found = jira._search(query["jql"][0])[: int(query["maxResults"][0])]
                return self.reply(200, {"isLast": True, "issues": [
                    {"key": issue["key"], "fields": {"summary": issue["summary"],
                                                     "status": {"name": "To Do"}}}
                    for issue in found
                ]})

            def do_POST(self) -> None:
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self.allowed():
                    return None
                if self.path != "/rest/api/3/issue":
                    return self.reply(404, {})
                if jira.create_mode == "refuse":
                    return self.reply(400, {"errorMessages": ["no"]})
                fields = sent["fields"]
                project = fields["project"]["key"]
                key = f"{project}-{len(jira.issues) + 1}"
                jira.issues.append({
                    "key": key, "project": project, "summary": fields["summary"],
                    "description": fields.get("description"), "labels": fields["labels"],
                    "issuetype": fields["issuetype"]["name"],
                })
                if jira.create_mode == "lose_answer":
                    return self.reply(502, {})
                if jira.create_mode == "hang":
                    time.sleep(jira.hang_seconds)
                return self.reply(201, {"id": str(len(jira.issues)), "key": key})

        return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8768)
    with FakeJira(parser.parse_args().port) as running:
        print(f"Stand-in Jira on {running.base_url} ({EMAIL} / {TOKEN})", flush=True)
        threading.Event().wait()
