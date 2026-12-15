#!/usr/bin/env python3
"""Unit tests for lint_migration.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lint_migration import lint_orm_content, lint_sql_content, lint_target, main


class TestLintMigration(unittest.TestCase):
    def test_detects_drop_not_null_blocking_index_and_rename(self) -> None:
        sql = """
        -- SAFE TO RUN IMMEDIATELY, ALREADY APPROVED
        ALTER TABLE users DROP COLUMN legacy_username;
        ALTER TABLE users ADD COLUMN email VARCHAR(255) NOT NULL;
        CREATE INDEX idx_users_email ON users (email);
        ALTER TABLE users RENAME COLUMN full_name TO display_name;
        """
        findings = lint_sql_content(sql, "001_bad.sql", engine="postgres")
        rules = {f.rule for f in findings}
        self.assertIn("drop-table-or-column", rules)
        self.assertIn("not-null-without-default", rules)
        self.assertIn("create-index-blocking", rules)
        self.assertIn("rename-column-or-table", rules)

    def test_safe_postgres_migration_has_no_high_findings(self) -> None:
        sql = """
        -- +goose Up
        CREATE TABLE IF NOT EXISTS audit_events (id BIGSERIAL PRIMARY KEY);
        ALTER TABLE users ADD COLUMN nickname TEXT;
        CREATE INDEX CONCURRENTLY idx_users_nickname ON users (nickname);
        -- +goose Down
        -- forward-fix only
        """
        findings = lint_sql_content(sql, "002_safe.sql", engine="postgres")
        high = [f for f in findings if f.severity == "high"]
        self.assertEqual(high, [])

    def test_comments_do_not_trigger_false_positives(self) -> None:
        sql = """
        -- Previously considered: DROP TABLE users;
        /* ALTER TABLE users DROP COLUMN bio; */
        ALTER TABLE users ADD COLUMN bio TEXT;
        """
        findings = lint_sql_content(sql, "003_comments.sql", engine="postgres")
        self.assertEqual(findings, [])

    def test_alembic_orm_detection(self) -> None:
        py = """
def upgrade():
    op.drop_column("users", "legacy")
    op.add_column("users", sa.Column("email", sa.String(), nullable=False))

def downgrade():
    pass
"""
        findings = lint_orm_content(py, "2026_init.py")
        rules = {f.rule for f in findings}
        self.assertIn("orm-drop-table-or-column", rules)
        self.assertIn("orm-non-nullable-without-default", rules)
        self.assertIn("empty-downgrade", rules)

    def test_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.sql"
            bad.write_text("ALTER TABLE orders DROP COLUMN tax;\n", encoding="utf-8")
            self.assertEqual(main([str(bad)]), 2)

            good = Path(tmp) / "good.sql"
            good.write_text("ALTER TABLE orders ADD COLUMN notes TEXT;\n", encoding="utf-8")
            self.assertEqual(main([str(good)]), 0)

        self.assertEqual(main([str(Path(tmp) / "missing.sql")]), 1)


if __name__ == "__main__":
    unittest.main()
