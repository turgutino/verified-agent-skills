#!/usr/bin/env python3
"""Self-test for boundary_test.py — spins up a REAL local HTTP server
(stdlib http.server, no framework dependency) with known behavior, then
runs boundary_test.py against it as a real subprocess making real HTTP
requests. No mocking of the network layer."""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SCRIPT = Path(__file__).parent / "boundary_test.py"


class TestHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # silence request logging in test output

    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        if auth == "Bearer valid_token":
            self._respond(200, {"ok": True})
        elif auth == "":
            self._respond(401, {"error": "missing auth"})
        else:
            self._respond(401, {"error": "invalid token"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b""
        content_type = self.headers.get("Content-Type", "")

        if "application/json" not in content_type:
            self._respond(415, {"error": "expected application/json"})
            return
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            self._respond(400, {"error": "invalid JSON"})
            return
        if "name" not in body:
            self._respond(400, {"error": "name is required"})
            return
        self._respond(201, {"created": True, "name": body["name"]})

    def _respond(self, status, payload):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())


def run_server():
    server = HTTPServer(("127.0.0.1", 0), TestHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def run_boundary_test(args):
    result = subprocess.run(
        [sys.executable, str(SCRIPT)] + args,
        capture_output=True, text=True, timeout=30,
    )
    return result.returncode, json.loads(result.stdout)


def test_auth_boundary_cases():
    server, port = run_server()
    try:
        code, report = run_boundary_test([
            f"http://127.0.0.1:{port}/resource",
            "--auth-header", "Authorization: Bearer valid_token",
        ])
        assert code == 0, report
        by_case = {r["case"]: r for r in report["results"]}

        assert by_case["happy_path"]["response"]["status"] == 200, by_case["happy_path"]
        assert by_case["no_auth_header"]["response"]["status"] == 401, by_case["no_auth_header"]
        assert by_case["invalid_auth_token"]["response"]["status"] == 401, by_case["invalid_auth_token"]
        print("test_auth_boundary_cases: OK")
    finally:
        server.shutdown()


def test_malformed_input_cases():
    server, port = run_server()
    try:
        code, report = run_boundary_test([
            f"http://127.0.0.1:{port}/resource",
            "--method", "POST",
            "--json-body", '{"name": "widget"}',
        ])
        assert code == 0, report
        by_case = {r["case"]: r for r in report["results"]}

        assert by_case["happy_path"]["response"]["status"] == 201, by_case["happy_path"]
        assert by_case["missing_field_name"]["response"]["status"] == 400, by_case["missing_field_name"]
        assert by_case["invalid_json_syntax"]["response"]["status"] == 400, by_case["invalid_json_syntax"]
        assert by_case["wrong_content_type"]["response"]["status"] == 415, by_case["wrong_content_type"]
        print("test_malformed_input_cases: OK")
    finally:
        server.shutdown()


def test_unreachable_server_reports_error_not_crash():
    code, report = run_boundary_test(["http://127.0.0.1:1/nothing-listens-here"])
    assert code == 1
    assert report["results"][0]["response"]["error"] is not None
    print("test_unreachable_server_reports_error_not_crash: OK")


if __name__ == "__main__":
    test_auth_boundary_cases()
    test_malformed_input_cases()
    test_unreachable_server_reports_error_not_crash()
    print("\nAll tests passed.")
