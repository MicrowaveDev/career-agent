import json
from unittest.mock import patch

from career_agent import contacts
from tests.helpers import CompanyReviewFixture, RegistryTestCase


class TestReviewedArchive(RegistryTestCase):
    def setUp(self):
        super().setUp()
        self.fixture = CompanyReviewFixture(self.root)

    def test_commit_then_archive_and_failed_review_leaves_source(self):
        f = self.fixture
        inbox = f.root / "inbox"
        inbox.mkdir()
        profile = inbox / "profile.html"
        profile.write_bytes(f.profile.read_bytes())
        f.profile = profile
        snapshot = f.snapshot(False)
        decision = f.review(snapshot, scope="unknown")
        decision["priority"] = None
        with patch.object(contacts, "BASE", f.root):
            with self.assertRaises(ValueError):
                f.apply(decision)
            self.assertTrue(profile.exists())
            self.assertEqual(json.loads(f.registry.read_text()), [])
            decision["priority"] = 2
            result = f.apply(decision)
        self.assertTrue(result["review_applied"])
        self.assertEqual(result["archive"]["status"], "archived")
        self.assertFalse(profile.exists())
        record = json.loads(f.registry.read_text())[0]
        self.assertEqual(record["review_status"], "approved")
        self.assertEqual(record["html_archive"]["html_sha256"], snapshot["html_sha256"])
        self.assertEqual(record["profile_snapshot"]["html_file"], str(profile.resolve()))

    def test_archive_failure_returns_retry_without_undoing_import(self):
        f = self.fixture
        snapshot = f.snapshot(False)
        with patch.object(contacts.html_archive, "archive", side_effect=OSError("disk error")):
            result = f.apply(f.review(snapshot, scope="unknown"))
        self.assertTrue(result["review_applied"])
        self.assertEqual(result["archive"]["status"], "pending")
        self.assertIn("archive-html", result["archive"]["retry_argv"])
        self.assertEqual(json.loads(f.registry.read_text())[0]["review_status"], "approved")
        self.assertTrue(f.profile.exists())
