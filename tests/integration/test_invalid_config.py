"""Configuration failures are recoverable and happen before any application writes."""

import json
import subprocess
import sys

from tests.helpers import ROOT, CompanyReviewFixture, RegistryTestCase


class TestInvalidConfig(RegistryTestCase):
    subprocess_cli = True

    def test_help_never_reads_configuration_and_setup_returns_structured_errors(self):
        for value in (
            "{",
            "[]",
            '{"candidate": []}',
            '{"resumes": []}',
            '{"resumes": {"bn": []}}',
            '{"resumes": {"bn": {"pdf": 123}}}',
            '{"candidate": {"years_experience": "many"}}',
            '{"messages_file": []}',
            '{"timezone": "Not/A_Timezone"}',
        ):
            with self.subTest(config=value):
                self.config.write_text(value)
                original = self.registry.read_bytes()
                for flags in (("help",), ("--help",), ("help", "setup")):
                    self.assertTrue(self.run_cli(*flags).stdout)
                result = self.run_cli("setup", code=1)
                self.assertEqual(result.envelope["code"], "invalid_config")
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(
                    result.envelope["next_action"]["instructions_file"], str(ROOT / "ONBOARDING.md")
                )
                self.assertEqual(self.registry.read_bytes(), original)
                self.assertEqual(self.config.read_text(), value)

    def test_importing_application_does_not_read_candidate_configuration(self):
        script = """
import os
import sys
from pathlib import Path
forbidden = Path(os.environ['CAREER_AGENT_CONFIG']).resolve()
def deny_config(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(os.fsdecode(args[0])).resolve() == forbidden:
        raise AssertionError('Import read candidate configuration')
sys.addaudithook(deny_config)
from career_agent import cli, contacts, settings
assert not settings.CONFIG
assert not settings.CANDIDATE
print('no config reads')
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "no config reads")

    def test_invalid_timezone_blocks_reviewed_import_before_save_or_archive(self):
        fixture = CompanyReviewFixture(self.root)
        snapshot = fixture.snapshot(with_company=False)
        review = self.root / "review.json"
        review.write_text(json.dumps(fixture.review(snapshot, scope="unknown")))
        config = json.loads(self.config.read_text())
        config["timezone"] = "Not/A_Timezone"
        self.config.write_text(json.dumps(config))
        original = self.registry.read_bytes()
        html_before = fixture.profile.read_bytes()
        result = self.run_cli(
            "save-profile",
            str(fixture.snapshot_file),
            "--url",
            snapshot["linkedin_url"],
            "--review-file",
            str(review),
            code=1,
        )
        self.assertEqual(result.envelope["code"], "invalid_config")
        self.assertIn("timezone", result.envelope["message"])
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertEqual(fixture.profile.read_bytes(), html_before)
        self.assertFalse((self.root / "archive").exists())
        # Repairing the one bad setting allows exactly the same import to succeed.
        config["timezone"] = "UTC"
        self.config.write_text(json.dumps(config))
        saved = self.run_cli(
            "save-profile",
            str(fixture.snapshot_file),
            "--url",
            snapshot["linkedin_url"],
            "--review-file",
            str(review),
        )
        self.assertEqual(saved.data["contact"]["review_status"], "approved")
        self.assertEqual(len(json.loads(self.registry.read_text())), 1)
