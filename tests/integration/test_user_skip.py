import json
import tempfile
import unittest
from pathlib import Path

from career_agent import cli, contacts


class UserSkip(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.registry = Path(self.folder.name) / "contacts.json"
        self.registry.write_text("[]")
        self.parser, _ = cli.build_parser()
        self.url = "https://www.linkedin.com/in/example/"

    def run_command(self, *argv):
        return contacts.execute(self.parser.parse_args(["--registry", str(self.registry), *argv]))

    def test_skip_missing_contact_without_inventing_classification(self):
        r = self.run_command(
            "skip", self.url, "--name", "Example", "--reason", "Explicit user decision"
        )
        self.assertEqual(r["review_status"], "skipped")
        self.assertEqual(r["review"]["source"], "user_instruction")
        self.assertIsNone(r["role"])
        self.assertIsNone(r["resume"])
        self.assertIsNone(r["sent_at"])
        rows = contacts.read_registry(self.registry)
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.run_command("top")["returned_count"], 0)
        self.assertEqual(self.run_command("find", "Example")["counts"]["found"], 1)
        self.assertNotIn("profile_snapshot", rows[0])
        with self.assertRaises(contacts.WorkflowError) as error:
            self.run_command("message", self.url)
        self.assertEqual(error.exception.code, "contact_skipped")

    def test_partial_reclassification_is_atomic_and_full_reopen_works(self):
        self.run_command("skip", self.url, "--name", "Example", "--reason", "User decision")
        before = self.registry.read_bytes()
        with self.assertRaises(ValueError):
            self.run_command("update", self.url, "--resume", "fr")
        self.assertEqual(self.registry.read_bytes(), before)
        result = self.run_command("update", self.url, "--role", "hr", "--resume", "fr")
        self.assertEqual(result["review_status"], "pending")
        self.assertEqual(contacts.read_registry(self.registry)[0]["resume"], "fr")

    def test_missing_name_and_sent_contact_refused(self):
        with self.assertRaises(ValueError):
            self.run_command("skip", self.url, "--reason", "User decision")
        self.assertEqual(json.loads(self.registry.read_text()), [])
        self.run_command("add", self.url, "--name", "Example", "--role", "hr", "--resume", "fr")
        self.run_command("mark-sent", self.url)
        before = self.registry.read_bytes()
        with self.assertRaises(ValueError):
            self.run_command("skip", self.url, "--reason", "User decision")
        self.assertEqual(self.registry.read_bytes(), before)
