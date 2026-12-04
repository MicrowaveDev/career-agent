"""First-run setup must guide the agent without writing personal state or sends."""

import json
import subprocess
import sys
from pathlib import Path

from tests.fixtures.html import PROFILE_HTML
from tests.helpers import ROOT, RegistryTestCase, make_contact


class TestOnboarding(RegistryTestCase):
    subprocess_cli = True

    def test_empty_install_returns_instructions_without_creating_any_files(self):
        missing_config = self.root / "not-created.json"
        self.registry.write_text("Not JSON: setup must not read the registry")
        before = set(self.root.iterdir())
        result = subprocess.run(
            [sys.executable, str(ROOT / "contacts.py"), "--registry", str(self.registry), "setup"],
            env=dict(self.environment, CAREER_AGENT_CONFIG=str(missing_config)),
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        envelope = json.loads(result.stdout)
        self.assertFalse(envelope["data"]["ready"])
        self.assertIn("config.json", envelope["data"]["missing"])
        instructions = Path(envelope["next_action"]["instructions_file"])
        self.assertEqual(instructions, ROOT / "ONBOARDING.md")
        self.assertTrue(instructions.is_file())
        self.assertEqual(set(self.root.iterdir()), before)

    def test_one_supplied_resume_is_enough_and_paths_are_config_relative(self):
        config = json.loads(self.config.read_text())
        config["resumes"] = {"fr": {"pdf": "fr.pdf"}}
        config["messages_file"] = "messages.local.json"
        self.config.write_text(json.dumps(config))
        result = self.run_cli("setup").data
        self.assertTrue(result["ready"], result["missing"])
        self.assertEqual(result["resume_codes"], ["fr"])
        self.assertEqual(
            Path(result["messages_file"]), (self.root / "messages.local.json").resolve()
        )

    def test_missing_drafts_block_send_bookkeeping_and_return_instructions(self):
        row = make_contact(
            review_status="approved",
            review_batch_id="reviewed",
            review={"reviewer": "test", "reason": "Evidence", "at": "2026-01-01T00:00:00Z"},
        )
        self.registry.write_text(json.dumps([row]))
        ((self.root / "messages.local.json").resolve()).unlink()
        original = self.registry.read_bytes()
        result = self.run_cli("message", row["linkedin_url"], "--mark-sent", code=1)
        self.assertEqual(result.envelope["code"], "setup_required")
        self.assertEqual(
            result.envelope["next_action"]["instructions_file"], str(ROOT / "ONBOARDING.md")
        )
        self.assertEqual(self.registry.read_bytes(), original)

    def test_partial_or_malformed_templates_report_setup_gaps(self):
        file = self.root / "messages.local.json"
        for value in (
            "Not JSON",
            "[]",
            json.dumps({"hr": {"bn": {"body": "{candidate_name.__class__}", "short_body": None}}}),
        ):
            with self.subTest(value=value):
                file.write_text(value)
                result = self.run_cli("setup").data
                self.assertFalse(result["ready"])
                self.assertTrue(result["missing"])
        config = json.loads(self.config.read_text())
        config["candidate"]["years_experience"] = None
        self.config.write_text(json.dumps(config))
        file.write_text(
            json.dumps({"hr": {"bn": {"body": "{years_experience}", "short_body": "Hello"}}})
        )
        self.assertTrue(
            any(
                "candidate.years_experience" in gap for gap in self.run_cli("setup").data["missing"]
            )
        )

    def test_review_export_requires_setup_before_creating_a_package(self):
        html = self.root / "profile.html"
        html.write_text(PROFILE_HTML)
        package = self.root / "new-package"
        (self.root / "bn.pdf").unlink()
        result = self.run_cli(
            "profile", str(html), "--export-review", str(package), "--summary", code=1
        )
        self.assertEqual(result.envelope["code"], "setup_required")
        self.assertFalse(package.exists())
        self.assertEqual(self.registry.read_text(), "[]\n")

    def test_setup_validates_short_length_and_selected_resume_sources(self):
        file = self.root / "messages.local.json"
        templates = json.loads(file.read_text())
        templates["hr"]["bn"]["short_body"] = "x" * 301
        file.write_text(json.dumps(templates))
        result = self.run_cli("setup").data
        self.assertFalse(result["ready"])
        self.assertTrue(any("exceeds 300" in gap for gap in result["missing"]))
        config = json.loads(self.config.read_text())
        config["resumes"]["fr"]["source"] = "missing.md"
        self.config.write_text(json.dumps(config))
        result = self.run_cli("setup").data
        self.assertTrue(any("resumes.fr.source" in gap for gap in result["missing"]))
