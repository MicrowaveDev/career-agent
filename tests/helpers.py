"""Shared temporary workspaces and CLI assertions for stdlib unittest."""

import atexit
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "contacts.py"
CONTACT_URL = "https://www.linkedin.com/in/Example-Person/"
_TEST_ENVIRONMENT = None


def write_candidate_config(root):
    """Write synthetic candidate settings and placeholder PDFs to a temp directory."""
    from tests.fixtures.messages import message_templates

    messages = root / "messages.local.json"
    messages.write_text(json.dumps(message_templates()), encoding="utf-8")
    resumes = {}
    for code in ("bn", "fr", "pr", "ai"):
        pdf = root / (code + ".pdf")
        pdf.write_bytes(b"%PDF-1.4 test fixture")
        resumes[code] = {"pdf": str(pdf)}
    path = root / "config.json"
    path.write_text(
        json.dumps(
            {
                "candidate": {
                    "name": "Candidate",
                    "location": "Example City",
                    "years_experience": 10,
                },
                "resumes": resumes,
                "messages_file": str(messages),
                "timezone": "Europe/Lisbon",
            }
        ),
        encoding="utf-8",
    )
    return path


def install_test_configuration():
    """Isolate settings before import, including subprocesses spawned by tests."""
    global _TEST_ENVIRONMENT
    if _TEST_ENVIRONMENT is not None:
        return
    if "career_agent.settings" in sys.modules or "career_agent.contacts" in sys.modules:
        raise RuntimeError("Import tests before application modules to isolate candidate settings")
    _TEST_ENVIRONMENT = tempfile.TemporaryDirectory(prefix="career-agent-test-settings-")
    path = write_candidate_config(Path(_TEST_ENVIRONMENT.name))
    previous = os.environ.get("CAREER_AGENT_CONFIG")
    os.environ["CAREER_AGENT_CONFIG"] = str(path)
    from career_agent import settings

    settings.ensure_loaded()

    def cleanup():
        if previous is None:
            os.environ.pop("CAREER_AGENT_CONFIG", None)
        else:
            os.environ["CAREER_AGENT_CONFIG"] = previous
        _TEST_ENVIRONMENT.cleanup()

    atexit.register(cleanup)


@dataclass(frozen=True)
class CLIResult:
    """Preserve real stdout/stderr separately from decoded envelope data."""

    returncode: int
    stdout: str
    stderr: str
    envelope: Optional[dict[str, Any]] = None

    @property
    def data(self):
        if self.envelope is None:
            raise ValueError("Text CLI responses do not contain JSON data")
        return self.envelope["data"]


class RegistryTestCase(unittest.TestCase):
    """Per-test synthetic registry, profile configuration and stdin/argv helpers."""

    def setUp(self):
        super().setUp()
        from career_agent import cli

        self.directory = tempfile.TemporaryDirectory(prefix="career-agent-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.registry = self.root / "contacts.json"
        self.registry.write_text("[]\n", encoding="utf-8")
        self.config = write_candidate_config(self.root)
        self.environment = dict(os.environ, CAREER_AGENT_CONFIG=str(self.config))
        self.parser, _ = cli.build_parser()

    def args(self, *flags):
        return self.parser.parse_args(["--registry", str(self.registry), *flags])

    def run_cli(self, *flags, code=0, stdin=None, subprocess_mode=None):
        """Exercise main/envelope in process; opt into real processes at boundaries."""
        from career_agent import cli

        argv = [sys.executable, str(SCRIPT), "--registry", str(self.registry), *flags]
        if subprocess_mode is None:
            subprocess_mode = getattr(self, "subprocess_cli", False)
        if subprocess_mode:
            process = subprocess.run(
                argv, input=stdin, text=True, capture_output=True, env=self.environment, timeout=30
            )
            status, stdout, stderr = process.returncode, process.stdout, process.stderr
        else:
            out, err = io.StringIO(), io.StringIO()
            with (
                patch.object(sys, "argv", argv[1:]),
                patch.object(sys, "stdin", io.StringIO(stdin or "")),
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                try:
                    status = cli.main()
                except SystemExit as error:
                    status = error.code
            stdout, stderr = out.getvalue(), err.getvalue()
        self.assertEqual(status, code, stderr or stdout)
        is_text = (
            flags[0] == "help"
            or "--help" in flags
            or "--text" in flags
            or ("--format" in flags and flags[flags.index("--format") + 1] == "agent")
        )
        envelope = None
        if status:
            self.assertEqual(stdout, "")
            envelope = json.loads(stderr)
            self.assertFalse(envelope["ok"])
            self.assertIn("next_action", envelope)
        elif not is_text:
            self.assertEqual(stderr, "")
            envelope = json.loads(stdout)
            self.assertTrue(envelope["ok"])
            self.assertIn("code", envelope)
            self.assertIn("next_action", envelope)
        return CLIResult(status, stdout, stderr, envelope)

    def add_contact(self):
        return self.run_cli(
            "add",
            "--url",
            "http://linkedin.com/in/Example-Person?trk=test#about",
            "--name",
            "Example Person",
            "--role",
            "hr",
            "--resume",
            "bn",
        ).data

    def populate(self, count=10):
        """Seed existing contacts; add-command behavior has its own lifecycle tests."""
        from career_agent import contacts

        rows = [
            make_contact(
                name="Alex",
                url="https://www.linkedin.com/in/person-%s/" % i,
                company={"name": "Example Inc"},
                channel="direct",
                previous_message="not_found",
                checked_at=contacts.now(),
                check_source="user_browser",
            )
            for i in range(count)
        ]
        existing = json.loads(self.registry.read_text(encoding="utf-8"))
        rows = existing + rows
        self.registry.write_text(json.dumps(rows), encoding="utf-8")
        return rows

    def decide(self, contact, batch, decision="approved", *extra):
        return self.run_cli(
            "review",
            "--url",
            contact["linkedin_url"],
            "--batch-id",
            batch["batch_id"],
            "--decision",
            decision,
            "--reviewer",
            "/root/contact-review",
            "--reason",
            "Profile evidence reviewed; suitable priority",
            "--role",
            contact["role"],
            "--resume",
            contact["resume"],
            "--priority",
            "3",
            *extra,
        ).data


def make_contact(name="Example", url="https://www.linkedin.com/in/example/", **fields):
    """Synthetic pending record; callers explicitly opt into approvals/sends."""
    from career_agent import contacts

    return {
        "name": name,
        "linkedin_url": url,
        "role": "hr",
        "resume": "bn",
        "status": "ready",
        "review_status": "pending",
        "channel": "unknown",
        "previous_message": "unknown",
        "added_at": contacts.now(),
        "sent_at": None,
        **fields,
    }


class HTMLTestCase(RegistryTestCase):
    def setUp(self):
        super().setUp()
        from tests.fixtures.html import PROFILE_HTML

        self.html = self.root / "alice.html"
        self.html.write_text(PROFILE_HTML, encoding="utf-8")


class CompanyReviewFixture:
    """Plain fixture object, never a borrowed TestCase/setUp lifecycle."""

    def __init__(self, root):
        from career_agent import cli
        from tests.fixtures.html import COMPANY_HTML, PROFILE_HTML

        self.root = root
        self.profile = root / "profile.html"
        self.profile.write_text(
            PROFILE_HTML.replace("Senior Full Stack Engineer", "Talent Partner")
            .replace("Vue &amp; Node.js applications.", "Technical recruiting.")
            .replace("Engineer at Example - Present", "Talent Partner at Acme - Present"),
            encoding="utf-8",
        )
        self.company = root / "company.html"
        self.company.write_text(COMPANY_HTML, encoding="utf-8")
        self.registry = root / "contacts.json"
        self.registry.write_text("[]\n", encoding="utf-8")
        self.parser, _ = cli.build_parser()

    def args(self, *flags):
        return self.parser.parse_args(["--registry", str(self.registry), *flags])

    def snapshot(self, with_company=True):
        from career_agent import company_context, contacts

        value = contacts.local_html_profile(self.profile)
        value["company_evidence"] = (
            [company_context.company_html(self.company, contacts.now)] if with_company else []
        )
        self.snapshot_file = self.root / "snapshot.json"
        self.snapshot_file.write_text(json.dumps(value), encoding="utf-8")
        return value

    def review(self, snapshot, scope="company_context"):
        return {
            "profile_sha256": snapshot["html_sha256"],
            "reviewer": "profile-agent",
            "decision": "approved",
            "reason": "Technical recruiting; company direction supports a backend introduction, scope ownership unknown. Priority 2; local HTML source.",
            "role": "hr",
            "resume": "bn",
            "priority": 2,
            "company": "Acme",
            "recruiting_scope": scope,
            "company_assessment": None,
        }

    def assessment(self, snapshot):
        item = snapshot["company_evidence"][0]
        return {
            "reviewer": "company-agent",
            "company_name": "Acme",
            "reason": "Saved careers page explicitly presents a backend opening. Recruiter ownership and eligibility are not established.",
            "recommended_resume": "bn",
            "observed_vacancies": [
                {
                    "title": "Senior Node.js Engineer",
                    "source_sha256": item["html_sha256"],
                    "evidence_quote": "We are hiring a Senior Node.js Engineer for our API platform.",
                    "url": "https://acme.example/jobs/123",
                }
            ],
            "potential_directions": [
                "AI application engineering is possible, not a confirmed vacancy."
            ],
            "source_hashes": [item["html_sha256"]],
            "limitations": ["Saved file freshness and recruiter ownership unknown."],
        }

    def apply(self, decision):
        from career_agent import contacts
        from tests.fixtures.html import PROFILE_URL

        path = self.root / "review.json"
        path.write_text(json.dumps(decision), encoding="utf-8")
        return contacts.execute(
            self.args(
                "save-profile",
                "--file",
                str(self.snapshot_file),
                "--url",
                PROFILE_URL,
                "--review-file",
                str(path),
            )
        )
