"""Tests for the job-application tracker CLI."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main


class TrackerCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db_path = Path(self.tmp.name) / "jobs.db"
        self.db_patch = patch.object(main, "DB", db_path)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)

    def run_cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        try:
            with patch.object(sys, "argv", ["main.py", *args]):
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    main.main()
        finally:
            self.last_stdout = stdout.getvalue()
            self.last_stderr = stderr.getvalue()
        return self.last_stdout, self.last_stderr

    def test_add_defaults_to_saved_and_lists(self):
        added, _ = self.run_cli("add", "--company", "Acme", "--role", "Junior Developer")
        self.assertEqual(added.strip(), "Added application #1.")
        listed, _ = self.run_cli("list")
        self.assertEqual(
            listed.strip(),
            "#1 | Acme | Junior Developer | saved | follow-up: -",
        )

    def test_add_stores_follow_up_notes_and_quoted_company(self):
        added, _ = self.run_cli(
            "add",
            "--company",
            "O'Reilly",
            "--role",
            "Editor",
            "--status",
            "applied",
            "--follow-up",
            "2026-12-20",
            "--notes",
            "Referral from Sam",
        )
        self.assertEqual(added.strip(), "Added application #1.")
        listed, _ = self.run_cli("list")
        self.assertIn(
            "#1 | O'Reilly | Editor | applied | follow-up: 2026-12-20",
            listed,
        )
        with main.db() as con:
            row = con.execute(
                "SELECT notes, applied_on, company FROM jobs WHERE id=1"
            ).fetchone()
        self.assertEqual(row["company"], "O'Reilly")
        self.assertEqual(row["notes"], "Referral from Sam")
        self.assertRegex(row["applied_on"], r"^\d{4}-\d{2}-\d{2}$")

    def test_list_and_stats_are_empty_before_any_applications(self):
        listed, _ = self.run_cli("list")
        stats, _ = self.run_cli("stats")
        self.assertEqual(listed.strip(), "No applications yet.")
        self.assertEqual(stats.strip(), "")

    def test_update_changes_status_and_reports_a_missing_id(self):
        self.run_cli("add", "--company", "Initech", "--role", "Engineer", "--status", "saved")
        self.run_cli("add", "--company", "Initrode", "--role", "Analyst", "--status", "applied")
        updated, _ = self.run_cli("update", "1", "--status", "interview")
        self.assertEqual(updated.strip(), "Updated.")
        listed, _ = self.run_cli("list")
        self.assertIn("#1 | Initech | Engineer | interview | follow-up: -", listed)
        self.assertIn("#2 | Initrode | Analyst | applied | follow-up: -", listed)
        missing, _ = self.run_cli("update", "99", "--status", "offer")
        self.assertEqual(missing.strip(), "Application not found.")
        with main.db() as con:
            statuses = {
                row["id"]: row["status"]
                for row in con.execute("SELECT id, status FROM jobs")
            }
        self.assertEqual(statuses, {1: "interview", 2: "applied"})

    def test_stats_groups_by_status_with_largest_count_first(self):
        self.run_cli("add", "--company", "A", "--role", "R", "--status", "offer")
        self.run_cli("add", "--company", "B", "--role", "R", "--status", "applied")
        self.run_cli("add", "--company", "C", "--role", "R", "--status", "applied")
        stats, _ = self.run_cli("stats")
        self.assertEqual(stats.strip().splitlines(), ["applied: 2", "offer: 1"])

    def test_list_shows_the_newest_id_first_on_the_same_day(self):
        self.run_cli("add", "--company", "First", "--role", "R1")
        self.run_cli("add", "--company", "Second", "--role", "R2")
        listed, _ = self.run_cli("list")
        self.assertLess(listed.index("#2 | Second"), listed.index("#1 | First"))

    def test_rejects_an_unknown_status(self):
        with self.assertRaises(SystemExit) as raised:
            self.run_cli("add", "--company", "A", "--role", "R", "--status", "hired")
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("invalid choice: 'hired'", self.last_stderr)
        self.assertEqual(self.last_stdout, "")
        with main.db() as con:
            count = con.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"]
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
