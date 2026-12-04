import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from career_agent import html_archive


class TestArchiveFiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.inbox = Path(self.temp.name)
        self.source = self.inbox / "Profile.html"
        self.source.write_text("<html>saved</html>")
        self.snapshot = {
            "source": "user_saved_html",
            "html_file": str(self.source),
            "html_sha256": sha256(self.source.read_bytes()).hexdigest(),
        }

    def test_move_with_resources_and_idempotent_retry(self):
        resources = self.inbox / "Profile_files"
        resources.mkdir()
        (resources / "style.css").write_text("body{}")
        result = html_archive.archive(self.snapshot, self.inbox)
        self.assertEqual(result["status"], "archived")
        self.assertFalse(self.source.exists())
        self.assertFalse(resources.exists())
        self.assertTrue(Path(result["html_file"]).is_file())
        self.assertTrue((Path(result["assets_directory"]) / "style.css").is_file())
        self.assertEqual(html_archive.archive(self.snapshot, self.inbox), result)

    def test_related_json_moves_by_url_and_hash_only(self):
        self.snapshot["linkedin_url"] = "https://www.linkedin.com/in/example/"
        raw = dict(self.snapshot)
        forms = {
            "profile.json": raw,
            "collect-result.json": {"data": {"contact": {"profile_snapshot": raw}}},
            "save-result.json": {"data": {"observed_profile": raw}},
        }
        for filename, value in forms.items():
            (self.inbox / filename).write_text(json.dumps(value))
        unrelated = self.inbox / "same-name-other-profile.json"
        unrelated.write_text(
            json.dumps(dict(raw, linkedin_url="https://www.linkedin.com/in/other/"))
        )
        different_hash = self.inbox / "newer-snapshot.json"
        different_hash.write_text(json.dumps(dict(raw, html_sha256="0" * 64)))
        bad = self.inbox / "broken.json"
        bad.write_text("broken")
        link = self.inbox / "link.json"
        link.symlink_to(self.inbox / "profile.json")
        result = html_archive.archive(self.snapshot, self.inbox)
        self.assertEqual(len(result["related_json_files"]), 3)
        for filename in forms:
            self.assertFalse((self.inbox / filename).exists())
            self.assertTrue((Path(result["html_file"]).parent / filename).is_file())
        self.assertTrue(unrelated.exists())
        self.assertTrue(different_hash.exists())
        self.assertTrue(bad.exists())
        self.assertTrue(link.is_symlink())
        self.assertEqual(html_archive.archive(self.snapshot, self.inbox), result)
        # A result written later can be collected by archive-html without re-importing.
        late = self.inbox / "late-result.json"
        late.write_text(json.dumps({"data": raw}))
        result = html_archive.archive(self.snapshot, self.inbox)
        self.assertEqual(len(result["related_json_files"]), 4)
        self.assertFalse(late.exists())

    def test_json_destination_conflict_keeps_sources(self):
        self.snapshot["linkedin_url"] = "https://www.linkedin.com/in/example/"
        artifact = self.inbox / "profile.json"
        artifact.write_text(json.dumps(self.snapshot))
        target = self.inbox / "archive" / self.snapshot["html_sha256"] / artifact.name
        target.parent.mkdir(parents=True)
        target.write_text("old")
        with self.assertRaisesRegex(ValueError, "JSON destination conflict"):
            html_archive.archive(self.snapshot, self.inbox)
        self.assertTrue(artifact.exists())
        self.assertTrue(self.source.exists())
        self.assertEqual(target.read_text(), "old")

    def test_changed_source_is_not_archived(self):
        self.source.write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            html_archive.archive(self.snapshot, self.inbox)
        self.assertTrue(self.source.exists())

    def test_collision_and_symlink_are_not_overwritten(self):
        target = self.inbox / "archive" / self.snapshot["html_sha256"] / self.source.name
        target.parent.mkdir(parents=True)
        target.write_text("other")
        with self.assertRaisesRegex(ValueError, "conflict"):
            html_archive.archive(self.snapshot, self.inbox)
        self.assertTrue(self.source.exists())
        self.assertEqual(target.read_text(), "other")
        target.unlink()
        target.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "symlink"):
            html_archive.archive(self.snapshot, self.inbox)

    def test_outside_inbox_and_extraction_do_not_move_files(self):
        result = html_archive.archive(self.snapshot, self.inbox / "other")
        self.assertEqual(result["status"], "not_applicable")
        self.assertTrue(self.source.exists())
