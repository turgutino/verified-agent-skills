#!/usr/bin/env python3
"""Self-tests for scan_auth_risks.py (regex + Python AST + Express route heuristics)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scan_auth_risks import scan_path


class ScanAuthRisksTests(unittest.TestCase):
    def test_clean_code_produces_zero_findings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clean = Path(tmp) / "handler.ts"
            clean.write_text(
                'export function getOrder(userId: string, orderId: string) {\n'
                '  const sql = "SELECT * FROM orders WHERE id = $1 AND user_id = $2";\n'
                '  return db.query(sql, [orderId, userId]);\n'
                '}\n',
                encoding="utf-8",
            )
            report = scan_path(Path(tmp))
            self.assertEqual(report["findingCount"], 0)
            self.assertEqual(report["highSeverityCount"], 0)

    def test_detects_privilege_escalation_tls_and_sql_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "routes.ts"
            bad.write_text(
                'const JWT_SECRET = "supersecret12345";\n'
                'const user = { role: req.body.role };\n'
                'const agent = new https.Agent({ rejectUnauthorized: false });\n'
                'const q = `SELECT * FROM users WHERE id = ${req.params.id}`;\n',
                encoding="utf-8",
            )
            report = scan_path(Path(tmp))
            rules = {f["rule"] for f in report["findings"]}
            self.assertIn("hardcoded-secret-assignment", rules)
            self.assertIn("privilege-mass-assignment", rules)
            self.assertIn("tls-verification-disabled", rules)
            self.assertIn("sql-string-interpolation", rules)
            self.assertGreaterEqual(report["highSeverityCount"], 4)

    def test_skips_test_files_by_default_and_includes_when_requested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            test_file = Path(tmp) / "auth.test.ts"
            test_file.write_text('const JWT_SECRET = "testsecret12345";\n', encoding="utf-8")
            default_report = scan_path(Path(tmp))
            self.assertEqual(default_report["findingCount"], 0)

            with_tests = scan_path(Path(tmp), include_tests=True)
            self.assertEqual(with_tests["findingCount"], 1)

    def test_python_ast_catches_unguarded_route_and_unsafe_deserialization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            py = Path(tmp) / "api.py"
            py.write_text(
                'import pickle, subprocess, yaml\n'
                '@app.post("/api/invoices/delete")\n'
                'def delete_invoice(cmd):\n'
                '    data = pickle.loads(cmd)\n'
                '    cfg = yaml.load(cmd)\n'
                '    subprocess.run(cmd, shell=True)\n'
                '    return data, cfg\n'
                '\n'
                '@app.get("/health")\n'
                'def health():\n'
                '    return {"ok": True}\n'
                '\n'
                '@app.post("/api/admin/users")\n'
                '@login_required\n'
                'def create_user():\n'
                '    return {"ok": True}\n',
                encoding="utf-8",
            )
            report = scan_path(Path(tmp))
            rules = {f["rule"] for f in report["findings"]}
            self.assertIn("python-route-missing-auth-guard", rules)
            self.assertIn("python-unsafe-deserialization", rules)
            self.assertIn("python-unsafe-yaml-load", rules)
            self.assertIn("python-subprocess-shell-injection", rules)
            # Only delete_invoice should trigger route-missing-auth-guard (not /health or @login_required)
            route_findings = [f for f in report["findings"] if f["rule"] == "python-route-missing-auth-guard"]
            self.assertEqual(len(route_findings), 1)
            self.assertIn("delete_invoice", route_findings[0]["message"])

    def test_express_route_missing_middleware_heuristic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "orders.js"
            js.write_text(
                'router.post("/api/orders", (req, res) => res.json({ ok: true }));\n'
                'router.post("/login", (req, res) => res.json({ ok: true }));\n',
                encoding="utf-8",
            )
            report = scan_path(Path(tmp))
            route_findings = [f for f in report["findings"] if f["rule"] == "express-route-missing-middleware"]
            self.assertEqual(len(route_findings), 1)
            self.assertIn("/api/orders", route_findings[0]["message"])


if __name__ == "__main__":
    unittest.main()
