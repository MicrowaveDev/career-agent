import json
import tempfile
import unittest
from pathlib import Path

from career_agent import contacts, priorities


class ResumeMigration(unittest.TestCase):
    def test_legacy_migration_preserves_review_send_dates_and_rank(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "contacts.json"
            row = {
                "linkedin_url": "https://www.linkedin.com/in/example/",
                "name": "Example",
                "role": "developer",
                "resume": "am",
                "review_status": "approved",
                "review_batch_id": "b",
                "review": {
                    "reviewer": "agent",
                    "reason": "Historical am choice",
                    "at": contacts.now(),
                },
                "added_at": contacts.now(),
                "sent_at": contacts.now(),
                "sent_source": "message_request",
                "company_assessment": {"recommended_resume": "am"},
            }
            row["priority"] = 2
            row["priority_review"] = {
                "reviewer": "agent",
                "reason": "Historical reason",
                "at": contacts.now(),
                "rank": 9,
                "evidence_hash": priorities.evidence_hash(row),
            }
            path.write_text(json.dumps([row]))
            before = path.read_bytes()
            loaded = contacts.read_registry(path)
            self.assertEqual(loaded[0]["resume"], "pr")
            self.assertEqual(path.read_bytes(), before)
            parser, _ = contacts.build_parser()
            result = contacts.execute(
                parser.parse_args(["--registry", str(path), "migrate-resumes"])
            )
            self.assertEqual(result["migrated_count"], 1)
            after = json.loads(path.read_text())[0]
            self.assertEqual(after["resume"], "pr")
            self.assertEqual(after["company_assessment"]["recommended_resume"], "pr")
            for key in (
                "review",
                "review_status",
                "review_batch_id",
                "sent_at",
                "sent_source",
                "added_at",
                "priority",
            ):
                self.assertEqual(after[key], row[key])
            self.assertEqual(
                after["priority_review"]["evidence_hash"], priorities.evidence_hash(after)
            )
            self.assertEqual(
                {k: v for k, v in after["priority_review"].items() if k != "evidence_hash"},
                {k: v for k, v in row["priority_review"].items() if k != "evidence_hash"},
            )
            before = path.read_bytes()
            self.assertEqual(
                contacts.execute(parser.parse_args(["--registry", str(path), "migrate-resumes"]))[
                    "migrated_count"
                ],
                0,
            )
            self.assertEqual(path.read_bytes(), before)

    def test_legacy_cli_alias_and_pdf(self):
        parser, _ = contacts.build_parser()
        self.assertEqual(parser.parse_args(["list", "--resume", "am"]).resume, "pr")
        self.assertEqual(parser.parse_args(["list", "--resume", "pr"]).resume, "pr")
        self.assertEqual(set(contacts.RESUMES), {"bn", "fr", "pr", "ai"})
        self.assertEqual(contacts.RESUMES["pr"].suffix, ".pdf")
