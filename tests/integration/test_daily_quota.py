"""Unlimited local imports: quota is compatibility diagnostics only."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from career_agent import cli, contacts


class DailyQuota(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.registry = self.root / "contacts.json"
        self.parser, _ = cli.build_parser()

    def seed(self, count):
        rows = [
            {
                "linkedin_url": "https://www.linkedin.com/in/existing-%s/" % i,
                "name": "Existing",
                "role": "hr",
                "resume": "fr",
                "added_at": contacts.now(),
                "sent_at": None,
            }
            for i in range(count)
        ]
        self.registry.write_text(json.dumps(rows))
        return rows

    def arguments(self, *args):
        return self.parser.parse_args(["--registry", str(self.registry), *args])

    def cli(self, *args, expected=0):
        result = subprocess.run(
            [
                sys.executable,
                str(contacts.BASE / "contacts.py"),
                "--registry",
                str(self.registry),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        return json.loads(result.stderr if expected else result.stdout)

    def batch(self, urls):
        tabs, profiles = [], []
        for index, url in enumerate(urls):
            path = self.root / ("profile-%s.json" % index)
            snapshot = {
                "source": "user_browser_dom",
                "linkedin_url": url,
                "name": "Person",
                "captured_at": contacts.now(),
                "evidence": {"top_card": "Person", "about": "About", "experience": "Engineer"},
            }
            path.write_text(json.dumps(snapshot))
            tabs.append(
                {
                    "requested_url": url,
                    "status": "captured",
                    "snapshot_file": str(path),
                    "observed_profile": contacts.observed_profile(snapshot),
                }
            )
            profiles.append({"url": url, "role": "hr", "resume": "fr"})
        manifest, decisions = self.root / "tabs.json", self.root / "decisions.json"
        manifest.write_text(json.dumps({"owner": "career-agent/import", "tabs": tabs}))
        decisions.write_text(json.dumps({"profiles": profiles}))
        return [
            "save-profiles",
            "--manifest",
            str(manifest),
            "--decisions",
            str(decisions),
            "--summary",
        ]

    def test_add_and_save_profile_above_former_cap(self):
        self.seed(50)
        self.cli(
            "add",
            "--url",
            "https://www.linkedin.com/in/over/",
            "--name",
            "Over",
            "--role",
            "hr",
            "--resume",
            "fr",
        )
        quota = self.cli("quota")["data"]
        self.assertFalse(quota["enabled"])
        self.assertEqual(quota["used"], 51)
        self.assertIsNone(quota["limit"])
        self.assertIsNone(quota["remaining"])
        self.assertIsNone(quota["resets_at"])
        self.batch(["https://www.linkedin.com/in/single-profile/"])
        self.cli(
            "save-profile",
            "--file",
            str(self.root / "profile-0.json"),
            "--url",
            "https://www.linkedin.com/in/single-profile/",
            "--role",
            "hr",
            "--resume",
            "fr",
        )
        self.assertEqual(len(json.loads(self.registry.read_text())), 52)
        before = self.registry.read_bytes()
        self.assertEqual(self.cli("quota")["next_action"]["type"], "agent")
        self.assertEqual(self.registry.read_bytes(), before)

    def test_batch_above_former_cap_still_validates_atomically(self):
        self.seed(50)
        command = self.batch(
            ["https://www.linkedin.com/in/new-one/", "https://www.linkedin.com/in/new-two/"]
        )
        decisions = self.root / "decisions.json"
        payload = json.loads(decisions.read_text())
        payload["profiles"][1]["role"] = "invalid"
        decisions.write_text(json.dumps(payload))
        before = self.registry.read_bytes()
        self.cli(*command, expected=1)
        self.assertEqual(self.registry.read_bytes(), before)
        payload["profiles"][1]["role"] = "hr"
        decisions.write_text(json.dumps(payload))
        result = self.cli(*command)["data"]
        self.assertEqual((result["saved_count"], result["created_count"]), (2, 2))
        self.assertFalse(result["daily_quota"]["enabled"])
        self.assertEqual(len(json.loads(self.registry.read_text())), 52)

    def test_diagnostic_counts_use_lisbon_dates(self):
        rows = [{"added_at": "2026-06-30T22:59:59Z"}, {"added_at": "2026-06-30T23:00:00Z"}]
        quota = contacts.daily_quota(rows, at="2026-06-30T23:30:00Z")
        self.assertEqual(quota["date"], "2026-07-01")
        self.assertEqual(quota["used"], 1)
        self.assertEqual(contacts.daily_quota(rows, at="2026-07-01T23:00:00Z")["used"], 0)
        self.assertIsNone(quota["resets_at"])


if __name__ == "__main__":
    unittest.main()
