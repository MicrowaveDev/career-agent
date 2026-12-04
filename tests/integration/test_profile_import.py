import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from career_agent import contacts
from tests.helpers import CONTACT_URL as URL
from tests.helpers import SCRIPT, RegistryTestCase


class TestProfileImport(RegistryTestCase):
    def test_offline_batch_save_is_atomic_and_close_is_rejected(self):
        root = Path(self.directory.name)
        folder = root / "tabs"
        folder.mkdir()
        tabs, rows = [], []
        for index in range(2):
            url = "https://www.linkedin.com/in/batch-%s/" % index
            path = folder / (str(index) + ".json")
            snapshot = {
                "source": "user_browser_dom",
                "linkedin_url": url,
                "name": "Person",
                "captured_at": contacts.now(),
                "evidence": {
                    "top_card": "Person Engineer",
                    "about": "About",
                    "experience": "Engineer",
                },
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
            rows.append(
                {"url": url, "role": "developer", "resume": "fr", "company": {"name": "Example"}}
            )
        manifest, decisions = root / "tabs.json", root / "classifications.json"
        manifest.write_text(json.dumps({"owner": "career-agent/import", "tabs": tabs}))
        rows[1]["role"] = "wrong"
        decisions.write_text(json.dumps({"profiles": rows}))
        before = self.registry.read_bytes()
        error = json.loads(
            self.run_cli(
                "save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), code=1
            ).stderr
        )
        self.assertIn("profiles[1]", error["message"])
        self.assertEqual(self.registry.read_bytes(), before)
        rows.pop()
        decisions.write_text(json.dumps({"profiles": rows}))
        self.run_cli(
            "save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), code=1
        )
        self.assertEqual(self.registry.read_bytes(), before)
        rows.append({"url": tabs[1]["requested_url"], "role": "hr", "resume": "bn"})
        decisions.write_text(json.dumps({"profiles": rows}))
        error = json.loads(
            self.run_cli(
                "save-profiles",
                "--manifest",
                str(manifest),
                "--decisions",
                str(decisions),
                "--close",
                code=2,
            ).stderr
        )
        self.assertEqual(error["code"], "invalid_arguments")
        self.assertEqual(self.registry.read_bytes(), before)
        # Exercise main's JSON serialization in a real subprocess, without browser access.
        actual = self.run_cli(
            "save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), "--summary"
        ).data
        self.assertEqual(actual["saved_count"], 2)
        self.assertEqual(actual["created_count"], 2)
        self.assertEqual(actual["review_invalidated_count"], 0)
        self.assertEqual(len(actual["contacts"]), 2)
        self.assertEqual(actual["review_queue"]["unassigned_pending_count"], 2)
        self.assertTrue(all("profile_snapshot" not in row for row in actual["contacts"]))
        self.assertNotIn("cleanup", actual)

    def test_snapshot_import_refresh_and_review_invalidation(self):
        snapshot = {
            "source": "user_browser_dom",
            "captured_at": "2026-11-30T18:00:00Z",
            "linkedin_url": URL,
            "name": "Example Person",
            "evidence": {
                "top_card": "Example Person\nEngineer at Example",
                "about": "Node.js product engineer",
                "experience": None,
            },
        }
        path = Path(self.directory.name) / "profile.json"
        # Real profile stdout can be passed straight back to save-profile.
        path.write_text(json.dumps({"ok": True, "data": snapshot}), encoding="utf-8")
        saved = self.run_cli(
            "save-profile",
            "--file",
            str(path),
            "--url",
            URL,
            "--role",
            "developer",
            "--resume",
            "bn",
            "--company",
            "Example",
        ).data
        self.assertTrue(saved["created"])
        self.assertEqual(saved["contact"]["profile_snapshot"]["name"], "Example Person")
        self.assertEqual(saved["contact"]["channel"], "unknown")
        self.populate(9)
        batch = self.run_cli("review-batch").data
        self.decide(saved["contact"], batch)
        self.run_cli(
            "update", "--url", URL, "--channel", "free_inmail", "--previous-message", "not_found"
        )
        snapshot["captured_at"] = "2026-11-30T19:00:00Z"
        snapshot["warnings"] = ["Different warning"]
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        refreshed = self.run_cli("save-profile", "--file", str(path), "--url", URL).data
        self.assertFalse(refreshed["created"])
        self.assertFalse(refreshed["review_invalidated"])
        self.assertEqual(refreshed["contact"]["review_status"], "approved")
        self.assertEqual(refreshed["contact"]["profile_checked_at"], snapshot["captured_at"])
        self.assertEqual(refreshed["contact"]["channel"], "free_inmail")
        changed = self.run_cli(
            "save-profile", "--file", str(path), "--url", URL, "--company", "New Company"
        ).data
        self.assertTrue(changed["review_invalidated"])
        self.assertEqual(changed["contact"]["review_status"], "pending")
        self.assertEqual(changed["contact"]["review_batch_id"], batch["batch_id"])
        self.decide(changed["contact"], batch)
        snapshot["evidence"]["about"] = "Now operating a different business"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        changed = self.run_cli("save-profile", "--file", str(path), "--url", URL).data
        self.assertTrue(changed["review_invalidated"])
        before = self.registry.read_bytes()
        self.run_cli("save-profile", "--file", str(path), "--url", "linkedin.com/in/other", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        path.write_text('{"ok":false,"data":{}}', encoding="utf-8")
        self.run_cli("save-profile", "--file", str(path), "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_snapshot_stdin_import(self):
        snapshot = {
            "source": "user_browser_dom",
            "linkedin_url": URL,
            "captured_at": "2026-11-30T18:00:00Z",
            "name": "Example",
            "evidence": {"top_card": "Example\nFounder"},
        }
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--registry",
                str(self.registry),
                "save-profile",
                "--file",
                "-",
                "--url",
                URL,
                "--role",
                "founder",
                "--resume",
                "pr",
            ],
            input=json.dumps(snapshot),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        envelope = json.loads(result.stdout)
        self.assertEqual(envelope["code"], "profile_saved")
        self.assertEqual(envelope["next_action"]["type"], "user")

    def test_collect_combines_capture_save_and_observations(self):
        snapshot = {
            "source": "user_browser_dom",
            "linkedin_url": URL,
            "name": "Example",
            "captured_at": "2026-11-30T18:00:00Z",
            "evidence": {"top_card": "Example\nFounder"},
        }
        parser, _ = contacts.build_parser()
        args = parser.parse_args(
            [
                "--registry",
                str(self.registry),
                "collect",
                "--html",
                "saved.html",
                "--url",
                URL,
                "--role",
                "founder",
                "--resume",
                "pr",
                "--channel",
                "free_inmail",
                "--previous-message",
                "not_found",
                "--summary",
            ]
        )
        with patch.object(contacts, "local_html_profile", return_value=snapshot) as capture:
            result = contacts.execute(args)
        capture.assert_called_once_with(Path("saved.html"), URL)
        self.assertTrue(result["created"])
        self.assertEqual(result["contact"]["channel"], "free_inmail")
        self.assertEqual(result["contact"]["previous_message"], "not_found")
        compact = contacts.output_data(args, result)
        self.assertNotIn("profile_snapshot", compact["contact"])
        self.assertEqual(compact["observed_profile"]["excerpts"]["top_card"], "Example\nFounder")
        self.assertEqual(compact["observed_profile"]["captured_at"], snapshot["captured_at"])
        self.assertEqual(compact["review_queue"]["needed_for_new_batch"], 9)
        self.assertIn("profile_snapshot", json.loads(self.registry.read_text())[0])
        before = self.registry.read_bytes()
        with patch.object(
            contacts,
            "local_html_profile",
            side_effect=contacts.WorkflowError("profile_mismatch", "Wrong profile"),
        ):
            with self.assertRaises(contacts.WorkflowError):
                contacts.execute(args)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_profile_summary_preserves_full_file_and_cannot_be_imported(self):
        snapshot = {
            "source": "user_browser_dom",
            "linkedin_url": URL,
            "name": "Example",
            "captured_at": "2026-11-30T18:00:00Z",
            "evidence": {
                "top_card": "Example",
                "about": "Long evidence " * 500,
                "experience": "Engineer",
            },
        }
        path = Path(self.directory.name) / "full-profile.json"
        parser, _ = contacts.build_parser()
        args = parser.parse_args(
            [
                "--registry",
                str(self.registry),
                "profile",
                "--html",
                "saved.html",
                "--url",
                URL,
                "--output",
                str(path),
                "--summary",
            ]
        )
        with patch.object(contacts, "local_html_profile", return_value=snapshot):
            result = contacts.execute(args)
        self.assertEqual(json.loads(path.read_text()), snapshot)
        compact = contacts.output_data(args, result)
        self.assertTrue(compact["excerpt_truncated"]["about"])
        self.assertEqual(compact["snapshot_file"], str(path.resolve()))
        action = contacts.next_action(args, result)
        self.assertEqual(action["snapshot_file"], str(path.resolve()))
        self.assertIn(str(path.resolve()), action["save_argv"])
        with self.assertRaises(ValueError):
            contacts.validate_snapshot(compact, URL)
        saved = self.run_cli(
            "save-profile",
            "--url",
            URL,
            "--file",
            str(path),
            "--role",
            "developer",
            "--resume",
            "bn",
        ).data
        self.assertEqual(
            saved["contact"]["profile_snapshot"]["evidence"]["about"], snapshot["evidence"]["about"]
        )
        before = self.registry.read_bytes()
        for invalid_output in (self.registry, None):
            args.output = invalid_output
            with patch.object(contacts, "local_html_profile") as capture:
                with self.assertRaises(ValueError):
                    contacts.execute(args)
                capture.assert_not_called()
        self.assertEqual(self.registry.read_bytes(), before)
