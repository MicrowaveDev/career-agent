"""Benchmark harness checks; no browser access and no production registry writes."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from career_agent import benchmark


class BenchmarkHarness(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = self.root / "run"
        self.registry = self.root / "contacts.json"
        self.old = {
            "linkedin_url": "https://www.linkedin.com/in/old/",
            "name": "Old",
            "notes": "Keep byte values",
            "role": "hr",
            "resume": "fr",
            "added_at": "2026-11-30T18:00:00Z",
            "sent_at": None,
        }
        self.registry.write_text(json.dumps([self.old]))
        benchmark.initialize(self.report, self.registry)

    def test_source_manifest_includes_package_implementation(self):
        meta = json.loads((self.report / "benchmark-meta.json").read_text())
        self.assertIn("contacts.py", meta["files"])
        self.assertIn("career_agent/contacts.py", meta["files"])
        self.assertIn("career_agent/settings.py", meta["files"])

    def test_error_contract_keeps_stderr_and_original_next_action(self):
        error = {
            "ok": False,
            "code": "html_profile_mismatch",
            "data": {"file": "missing.html"},
            "next_action": {"argv": ["profile", "--html", "corrected.html"]},
        }
        response = subprocess.CompletedProcess([], 1, "", json.dumps(error))
        with patch.object(benchmark.subprocess, "run", return_value=response):
            payload, code = benchmark.run_command(
                self.report, "failed", ["profile", "--html", "missing.html"]
            )
        self.assertEqual(code, 1)
        self.assertEqual(payload, error)
        self.assertEqual((self.report / "failed.stderr").read_text(), response.stderr)
        self.assertEqual(json.loads((self.report / "failed.json").read_text()), error)
        with patch.object(benchmark.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                benchmark.run_command(self.report, "failed", ["list"])
            run.assert_not_called()
        for returncode, output in ((1, "not JSON"), (0, "not JSON"), (1, '{"ok":true}')):
            result = subprocess.CompletedProcess([], returncode, output, output)
            self.assertFalse(benchmark.decode_result(result)["ok"])

    def test_manifest_cannot_collide_with_label_artifact(self):
        with patch.object(benchmark.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "conflicts"):
                benchmark.run_command(
                    self.report,
                    "preload",
                    ["profile", "--output", str(self.report / "preload.json")],
                )
            run.assert_not_called()
        self.assertFalse((self.report / "preload.json").exists())

    def test_exported_apply_command_runs_through_same_benchmark_and_records_phase(self):
        rows = [
            dict(
                self.old,
                linkedin_url="https://www.linkedin.com/in/export-%s/" % i,
                review_status="pending",
            )
            for i in range(10)
        ]
        self.registry.write_text(json.dumps([self.old, *rows]))
        urls = self.root / "ten.json"
        urls.write_text(json.dumps([row["linkedin_url"] for row in rows]))
        payload, code = benchmark.run_command(
            self.report,
            "batch",
            [
                "review-batch",
                "--urls-file",
                str(urls),
                "--export",
                str(self.root / "package"),
                "--summary",
            ],
            before="review_dispatch",
        )
        self.assertEqual(code, 0, payload)
        package = payload["data"]["review_package"]
        argv = package["apply_argv"]
        self.assertEqual(Path(argv[1]).name, "benchmark.py")
        self.assertIn(str(self.report.resolve()), argv)
        self.assertIn("review_applied", argv)
        decisions = Path(package["decisions_file"])
        value = json.loads(decisions.read_text())
        value["reviewer"] = "/root/independent"
        for row in value["decisions"]:
            row.update(
                decision="approved", reason="Observed role; source: example profile", priority=2
            )
        decisions.write_text(json.dumps(value))
        applied = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
        self.assertEqual(json.loads(applied.stdout)["data"]["applied_count"], 10)
        self.assertIn("review_applied", json.loads((self.report / "phase-times.json").read_text()))
        journal = [
            json.loads(line) for line in (self.report / "commands.jsonl").read_text().splitlines()
        ]
        self.assertEqual([row["label"] for row in journal], ["batch", "review-apply"])

    def test_real_stdin_save_and_failed_lookup_are_logged_once(self):
        url = "https://www.linkedin.com/in/new/"
        snapshot = {
            "source": "user_saved_html",
            "linkedin_url": url,
            "name": "New",
            "captured_at": benchmark.now(),
            "evidence": {"top_card": "New Founder"},
        }
        path = self.root / "snapshot.json"
        path.write_text(json.dumps(snapshot))
        payload, code = benchmark.run_command(
            self.report,
            "save",
            [
                "save-profile",
                "--file",
                "-",
                "--url",
                url,
                "--role",
                "founder",
                "--resume",
                "pr",
                "--summary",
            ],
            after="collection_end",
            input_file=path,
        )
        self.assertEqual(code, 0, payload)
        self.assertTrue(payload["data"]["created"])
        self.assertEqual(len(json.loads(self.registry.read_text())), 2)
        payload, code = benchmark.run_command(
            self.report, "missing", ["get", "--url", "https://www.linkedin.com/in/missing/"]
        )
        self.assertEqual(code, 1)
        self.assertFalse(payload["ok"])
        log = [
            json.loads(line) for line in (self.report / "commands.jsonl").read_text().splitlines()
        ]
        self.assertEqual([row["label"] for row in log], ["save", "missing"])
        self.assertIn("collection_end", json.loads((self.report / "phase-times.json").read_text()))
        with self.assertRaises(ValueError):
            benchmark.run_command(self.report, "send", ["mark-sent", "--url", url])

    def test_finish_checks_baseline_and_reviews_without_rewriting_contacts(self):
        added = [
            {
                "linkedin_url": "https://www.linkedin.com/in/new-%s/" % i,
                "role": "hr",
                "resume": "fr",
                "company": {"name": "Example"},
                "review_status": "approved",
                "review_batch_id": "new-batch",
                "name": "New",
                "added_at": "2026-11-30T18:00:00Z",
                "review": {
                    "reviewer": "/root/independent",
                    "reason": "Relevant engineer",
                    "at": "2026-11-30T19:00:00Z",
                },
                "sent_at": None,
            }
            for i in range(10)
        ]
        for row in added:
            row["profile_snapshot"] = {
                "source": "user_saved_html",
                "linkedin_url": row["linkedin_url"],
                "name": "New",
                "captured_at": benchmark.now(),
                "evidence": {"top_card": "New Engineer"},
                "browser": {"pinned": True, "expected_url_verified": True},
            }
        self.registry.write_text(json.dumps([self.old, *added]))
        before = self.registry.read_bytes()
        benchmark.mark(self.report, "review_dispatch")
        benchmark.mark(self.report, "review_applied")
        result = benchmark.finish(self.report, 10)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["reviews"], {"approved": 10})
        self.assertIn("review_complete", result["phase_times"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(result["freshness"]["counts"]["fresh"], 10)
        stale = json.loads(before)
        stale[1]["profile_snapshot"]["captured_at"] = "2000-01-01T00:00:00Z"
        self.registry.write_text(json.dumps(stale))
        stale_result = benchmark.finish(self.report, 10)
        self.assertFalse(stale_result["ok"])
        self.assertEqual(stale_result["freshness"]["counts"]["retained_previous"], 1)
        damaged = json.loads(before)
        damaged[0]["notes"] = "Changed"
        self.registry.write_text(json.dumps(damaged))
        result = benchmark.finish(self.report, 10)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["baseline_unchanged"])

    def test_local_html_raw_loss_cannot_be_hidden_by_restoring_baseline(self):
        url = "https://www.linkedin.com/in/refresh-one/"
        old = {
            "linkedin_url": url,
            "name": "Example",
            "role": "developer",
            "resume": "fr",
            "added_at": "2026-01-01T00:00:00Z",
            "sent_at": None,
            "review_status": "approved",
            "review_batch_id": "old-batch",
            "review": {"reviewer": "agent", "reason": "Reviewed", "at": "2026-01-01T00:00:00Z"},
            "profile_snapshot": {
                "source": "user_saved_html",
                "linkedin_url": url,
                "name": "Example",
                "captured_at": "2026-01-01T00:00:00Z",
                "evidence": {
                    "top_card": "Example",
                    "about": "Known about",
                    "experience": "Engineer",
                },
            },
        }
        self.registry.write_text(json.dumps([old]))
        cohort = self.root / "single.json"
        cohort.write_text(json.dumps([url]))
        # Single-profile reviewed HTML uses its own batch, not a discovery ten.
        report = self.root / "single-run"
        benchmark.initialize(report, self.registry, cohort)
        captured = {
            "source": "user_saved_html",
            "linkedin_url": url,
            "name": "Example",
            "captured_at": benchmark.now(),
            "evidence": {"top_card": "Example", "about": None, "experience": "Engineer"},
        }
        payload = {"ok": True, "data": captured}
        (report / "extract.json").write_text(json.dumps(payload))
        (report / "commands.jsonl").write_text(
            json.dumps(
                {"label": "extract", "ok": True, "argv": ["python3", "contacts.py", "profile"]}
            )
            + "\n"
        )
        # A stale saved snapshot cannot be reported as a successful fresh extraction.
        result = benchmark.finish(report, 0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["freshness"]["counts"]["restored"], 1)
        self.assertEqual(result["freshness"]["lost_sections"][url], ["about"])

    def test_refresh_mode_preserves_membership_other_records_and_measures_quality(self):
        rows = [
            {
                "linkedin_url": "https://www.linkedin.com/in/refresh-%s/" % i,
                "name": "New",
                "role": "hr",
                "resume": "fr",
                "added_at": "2026-11-30T18:00:00Z",
                "sent_at": None,
                "review_status": "pending",
                "review_batch_id": "original",
            }
            for i in range(10)
        ]
        self.registry.write_text(json.dumps([self.old, *rows]))
        urls = self.root / "cohort.json"
        urls.write_text(json.dumps([row["linkedin_url"] for row in rows]))
        report = self.root / "refresh"
        benchmark.initialize(report, self.registry, urls)
        for row in rows:
            row.update(
                review_status="approved",
                review={
                    "reviewer": "/root/independent",
                    "reason": "Observed",
                    "at": "2026-11-30T20:00:00Z",
                },
            )
            row["profile_snapshot"] = {
                "source": "user_saved_html",
                "linkedin_url": row["linkedin_url"],
                "name": "New",
                "captured_at": benchmark.now(),
                "evidence": {
                    "top_card": "New",
                    "about": "Known about",
                    "experience": "Current role",
                },
                "browser": {"pinned": True, "expected_url_verified": True},
            }
        self.registry.write_text(json.dumps([self.old, *rows]))
        result = benchmark.finish(report, 10)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["new_count"], 0)
        self.assertEqual(result["cohort_count"], 10)
        self.assertEqual(result["capture_quality"]["statuses"], {"sufficient": 10})
        self.assertEqual(result["capture_quality"]["sections_present"]["experience"], 10)


if __name__ == "__main__":
    unittest.main()
