#!/usr/bin/env python3
"""Run a systematic boundary-value test matrix against a REST endpoint —
happy path, auth boundary, and malformed/boundary input — using real HTTP
requests (urllib, stdlib only, no extra dependency). Prints a
reproducible request/response table instead of ad hoc individual calls.

This does NOT decide what's "correct" for a given API — it runs the
matrix and reports what actually happened, so the model can judge the
results against the specific endpoint's expected behavior.

Usage:
    python boundary_test.py <url> [--method GET] [--auth-header "Authorization: Bearer x"] [--json-body '{"field": "value"}']

Output: JSON report on stdout listing each test case with its actual
request and response. Exit 0 if all requests completed (regardless of
status codes — that's for the caller to judge), exit 1 on a connection
failure for every case (server unreachable).
"""
import argparse
import json
import sys
import urllib.error
import urllib.request


def make_request(url: str, method: str, headers: dict, body: bytes | None):
    req = urllib.request.Request(url, method=method, headers=headers, data=body)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {
                "status": resp.status,
                "body_preview": resp.read(2000).decode("utf-8", errors="replace"),
                "error": None,
            }
    except urllib.error.HTTPError as e:
        return {
            "status": e.code,
            "body_preview": e.read(2000).decode("utf-8", errors="replace"),
            "error": None,
        }
    except (urllib.error.URLError, TimeoutError) as e:
        return {"status": None, "body_preview": None, "error": str(e)}


def build_cases(url: str, method: str, auth_header: str | None, json_body_template: dict | None) -> list[dict]:
    cases = []

    base_headers = {}
    if auth_header:
        key, _, val = auth_header.partition(":")
        base_headers[key.strip()] = val.strip()

    # Happy path
    body = json.dumps(json_body_template).encode() if json_body_template else None
    headers = dict(base_headers)
    if body:
        headers["Content-Type"] = "application/json"
    cases.append({"name": "happy_path", "method": method, "headers": headers, "body": body})

    # Auth boundary (only meaningful if an auth header was provided at all)
    if auth_header:
        cases.append({"name": "no_auth_header", "method": method, "headers": {k: v for k, v in headers.items() if k.lower() != auth_header.split(":")[0].strip().lower()}, "body": body})
        bad_headers = dict(headers)
        auth_key = auth_header.split(":")[0].strip()
        bad_headers[auth_key] = bad_headers.get(auth_key, "") + "_invalid_tampered"
        cases.append({"name": "invalid_auth_token", "method": method, "headers": bad_headers, "body": body})

    # Malformed / boundary input (only meaningful for JSON-body requests)
    if json_body_template is not None:
        # Missing each field one at a time
        for key in json_body_template:
            variant = dict(json_body_template)
            del variant[key]
            cases.append({
                "name": f"missing_field_{key}",
                "method": method, "headers": headers,
                "body": json.dumps(variant).encode(),
            })
        # Empty body
        cases.append({"name": "empty_json_body", "method": method, "headers": headers, "body": b"{}"})
        # Invalid JSON
        cases.append({"name": "invalid_json_syntax", "method": method, "headers": headers, "body": b"{not valid json"})
        # Wrong content-type
        wrong_ct_headers = dict(headers)
        wrong_ct_headers["Content-Type"] = "text/plain"
        cases.append({"name": "wrong_content_type", "method": method, "headers": wrong_ct_headers, "body": body})

    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--method", default="GET")
    parser.add_argument("--auth-header")
    parser.add_argument("--json-body", type=json.loads)
    args = parser.parse_args()

    cases = build_cases(args.url, args.method, args.auth_header, args.json_body)

    results = []
    successes = 0
    for case in cases:
        response = make_request(args.url, case["method"], case["headers"], case["body"])
        if response["error"] is None:
            successes += 1
        results.append({
            "case": case["name"],
            "request": {
                "method": case["method"],
                "url": args.url,
                "headers": {k: v for k, v in case["headers"].items()},
                "body": case["body"].decode("utf-8", errors="replace") if case["body"] else None,
            },
            "response": response,
        })

    print(json.dumps({"url": args.url, "case_count": len(cases), "results": results}, indent=2))
    return 0 if successes > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
