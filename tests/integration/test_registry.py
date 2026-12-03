import json

from tests.helpers import CONTACT_URL as URL
from tests.helpers import RegistryTestCase


class TestRegistry(RegistryTestCase):
    def test_contact_lifecycle_and_duplicate_protection(self):
        added = self.add_contact()
        self.assertEqual(added["linkedin_url"], URL)
        self.assertIsNone(added["sent_at"])
        before = self.registry.read_bytes()
        self.run_cli(
            "add",
            "--url",
            URL,
            "--name",
            "Duplicate",
            "--role",
            "founder",
            "--resume",
            "pr",
            code=1,
        )
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.run_cli("get", "--url", URL).data, added)
        updated = self.run_cli(
            "update",
            "--url",
            URL,
            "--role",
            "founder",
            "--resume",
            "pr",
            "--company",
            "Example Inc",
        ).data
        self.assertEqual(updated["added_at"], added["added_at"])
        self.assertEqual(
            self.run_cli("list", "--unsent", "--role", "founder", "--resume", "pr").data, [updated]
        )
        self.assertEqual(self.run_cli("list", "--role", "hr").data, [])
        self.run_cli("mark-sent", "--url", URL, "--at", "2026-11-30T17:00:00", code=1)
        sent = self.run_cli("mark-sent", "--url", URL, "--at", "2026-11-30T18:00:00+01:00").data
        self.assertEqual(sent["sent_at"], "2026-11-30T17:00:00Z")
        self.assertEqual(self.run_cli("list", "--unsent").data, [])
        before = self.registry.read_bytes()
        self.run_cli("mark-sent", "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(len(self.run_cli("list").data), 1)

    def test_bad_registry_is_never_overwritten(self):
        for contents in ("broken JSON", "{}", '[{"name": "Incomplete"}]'):
            with self.subTest(contents=contents):
                self.registry.write_text(contents, encoding="utf-8")
                result = self.run_cli(
                    "add", "--url", URL, "--name", "Alex", "--role", "hr", "--resume", "bn", code=1
                )
                self.assertIn("message", json.loads(result.stderr))
                self.assertEqual(self.registry.read_text(encoding="utf-8"), contents)
        self.registry.unlink()
        self.assertEqual(self.run_cli("list").data, [])
        self.assertFalse(self.registry.exists())

    def test_contact_required_and_legacy_records(self):
        added = self.add_contact()
        self.assertEqual(added["status"], "ready")
        blocked = self.run_cli("update", "--url", URL, "--status", "contact_required").data
        self.assertIsNone(blocked["sent_at"])
        self.assertEqual(blocked["added_at"], added["added_at"])
        self.assertEqual(self.run_cli("list", "--unsent", "--status", "ready").data, [])
        self.assertEqual(self.run_cli("list", "--status", "contact_required").data, [blocked])
        self.assertEqual(self.run_cli("list", "--unsent").data, [blocked])
        self.run_cli("update", "--url", URL, "--status", "ready")
        self.assertEqual(len(self.run_cli("list", "--unsent", "--status", "ready").data), 1)
        second = self.run_cli(
            "add",
            "--url",
            "linkedin.com/in/second",
            "--name",
            "Second",
            "--role",
            "hr",
            "--resume",
            "bn",
            "--status",
            "contact_required",
        ).data
        self.assertEqual(second["status"], "contact_required")
        self.run_cli("update", "--url", URL, "--status", "invalid", code=2)
        del added["status"]
        self.registry.write_text(json.dumps([added]), encoding="utf-8")
        before = self.registry.read_bytes()
        self.assertEqual(self.run_cli("get", "--url", URL).data["status"], "ready")
        self.assertEqual(self.registry.read_bytes(), before)
        added["status"] = "invalid"
        self.registry.write_text(json.dumps([added]), encoding="utf-8")
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", URL, "--status", "ready", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_add_preserves_untouched_legacy_objects(self):
        legacy = self.add_contact()
        for key in ("channel", "previous_message", "status"):
            legacy.pop(key)
        self.registry.write_text(json.dumps([legacy]))
        self.run_cli(
            "add",
            "--url",
            "linkedin.com/in/new-person",
            "--name",
            "New",
            "--role",
            "hr",
            "--resume",
            "fr",
        )
        stored = json.loads(self.registry.read_text())
        self.assertEqual(stored[0], legacy)
        view = self.run_cli("get", "--url", URL).data
        self.assertEqual(view["channel"], "unknown")
        self.assertEqual(view["previous_message"], "unknown")
        self.assertEqual(
            self.run_cli("list", "--format", "urls").data,
            [URL, "https://www.linkedin.com/in/new-person/"],
        )
