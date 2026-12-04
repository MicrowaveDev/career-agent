import itertools
import json
from pathlib import Path
from unittest.mock import patch

from career_agent import cli, contacts
from tests.helpers import RegistryTestCase


class TestMessages(RegistryTestCase):
    def test_company_outreach_marks_peers_without_faking_personal_send(self):
        rows = self.populate()
        batch = self.run_cli("review-batch").data
        for row in batch["contacts"][:3]:
            self.decide(row, batch)
        first, second, third = rows[:3]
        draft = self.run_cli("message", "--url", first["linkedin_url"]).data
        self.assertEqual(draft["company_outreach_marked"], [])
        self.assertFalse(
            any("company_outreach" in r for r in json.loads(self.registry.read_text()))
        )
        result = self.run_cli("message", "--url", first["linkedin_url"], "--mark-sent").data
        self.assertEqual(len(result["company_outreach_marked"]), 9)
        peer = self.run_cli("get", "--url", second["linkedin_url"]).data
        self.assertIsNone(peer["sent_at"])
        self.assertEqual(peer["previous_message"], "not_found")
        self.assertEqual(peer["review_status"], "approved")
        self.assertEqual(peer["priority"], 3)
        self.assertEqual(peer["company_outreach"]["status"], "company_contacted")
        self.assertEqual(
            peer["company_outreach"]["contacts"][0]["linkedin_url"], first["linkedin_url"]
        )
        self.assertEqual(peer["company_outreach"]["contacts"][0]["sent_source"], "message_request")
        self.assertEqual(self.run_cli("top", "--limit", "10").data["returned_count"], 0)
        self.assertEqual(self.run_cli("list", "--sendable").data, [])
        self.assertEqual(len(self.run_cli("list", "--company-contacted").data), 9)
        # An explicit draft remains possible, with a warning and the other recipient.
        draft = self.run_cli("message", "--url", second["linkedin_url"]).data
        self.assertTrue(draft["warnings"])
        sent = self.run_cli("mark-sent", "--url", second["linkedin_url"]).data
        self.assertEqual(len(sent["company_outreach_marked"]), 8)
        peer = self.run_cli("get", "--url", third["linkedin_url"]).data
        self.assertEqual(len(peer["company_outreach"]["contacts"]), 2)
        self.run_cli("update", "--url", third["linkedin_url"], "--company", "Other Inc")
        peer = self.run_cli("get", "--url", third["linkedin_url"]).data
        self.assertNotIn("company_outreach", peer)
        before = self.registry.read_bytes()
        self.run_cli("mark-sent", "--url", first["linkedin_url"], code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("company-outreach")
        after = self.registry.read_bytes()
        self.run_cli("company-outreach")
        self.assertEqual(self.registry.read_bytes(), after)

    def test_all_twelve_templates_and_stored_contact(self):
        self.populate(20)
        batch = self.run_cli("review-batch").data
        texts = set()
        for index, (role, resume) in enumerate(
            itertools.product(("hr", "developer", "founder"), ("bn", "fr", "pr", "ai"))
        ):
            if index == 10:
                batch = self.run_cli("review-batch").data
            with self.subTest(role=role, resume=resume):
                contact = batch["contacts"][index % 10]
                self.decide(contact, batch, "approved", "--role", role, "--resume", resume)
                result = self.run_cli("message", "--url", contact["linkedin_url"]).data
                self.assertTrue(result["body"].startswith("Hi Alex,"))
                self.assertIn(" at Example Inc", result["body"])
                self.assertNotIn("{", result["body"])
                self.assertIsNone(result["subject"])
                self.assertFalse(result["sending_authorised"])
                self.assertTrue(Path(result["resume_path"]).is_file())
                self.assertEqual(
                    result["resume_link"], "[CV %s (PDF)](<%s>)" % (resume, result["resume_path"])
                )
                self.assertEqual((result["role"], result["resume"]), (role, resume))
                before_short = self.registry.read_bytes()
                short = self.run_cli("message", "--url", contact["linkedin_url"], "--short").data
                self.assertEqual(short["variant"], "short")
                self.assertEqual(short["character_limit"], 300)
                self.assertEqual(short["character_count"], len(short["body"]))
                self.assertLessEqual(len(short["body"]), 300)
                self.assertNotEqual(short["body"], result["body"])
                self.assertNotIn("attached", short["body"])
                self.assertIsNone(short["resume_link"])
                self.assertIsNone(short["resume_path"])
                self.assertIsNone(short["subject"])
                self.assertEqual(self.registry.read_bytes(), before_short)
                texts.add(result["body"])
        self.assertEqual(len(texts), 12)
        before = self.registry.read_bytes()
        url = batch["contacts"][0]["linkedin_url"]
        text = self.run_cli("message", "--url", url, "--text").stdout
        self.assertTrue(text.startswith("Hi Alex,"))
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("message", "--url", url, "--role", "hr", code=2)
        self.run_cli("message", "--role", "hr", "--resume", "bn", code=2)

    def test_drafts_need_no_channel_history_or_paid_confirmation(self):
        self.populate()
        batch = self.run_cli("review-batch").data
        contact = batch["contacts"][0]
        url = contact["linkedin_url"]
        self.decide(contact, batch)
        self.run_cli("update", "--url", url, "--previous-message", "unknown")
        before = self.registry.read_bytes()
        self.assertTrue(self.run_cli("message", "--url", url).data["draft_only"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("update", "--url", url, "--previous-message", "found")
        self.assertEqual(
            json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"],
            "previous_message_found",
        )
        self.assertIsNone(self.run_cli("get", "--url", url).data["sent_at"])
        self.run_cli(
            "update", "--url", url, "--previous-message", "not_found", "--channel", "unknown"
        )
        self.assertTrue(self.run_cli("message", "--url", url).data["body"])
        self.run_cli("update", "--url", url, "--channel", "paid_inmail")
        self.assertTrue(self.run_cli("message", "--url", url).data["draft_only"])
        draft = self.run_cli("message", "--url", url, "--allow-paid").data
        self.assertTrue(draft["subject"])
        self.assertFalse(draft["sending_authorised"])
        self.assertEqual(self.run_cli("list", "--sendable").data, [])
        self.run_cli(
            "update",
            "--url",
            url,
            "--channel",
            "free_inmail",
            "--checked-at",
            "2026-11-30T18:30:00Z",
        )
        self.assertEqual(len(self.run_cli("list", "--sendable").data), 1)
        self.assertTrue(self.run_cli("message", "--url", url).data["subject"])
        self.run_cli("update", "--url", url, "--channel", "direct")
        self.assertIsNone(self.run_cli("message", "--url", url).data["subject"])
        current = self.run_cli("get", "--url", url).data
        self.assertEqual(current["review_status"], "approved")
        self.assertEqual(current["check_source"], "user_browser")

    def test_message_request_records_once_without_claiming_browser_history(self):
        self.populate()
        batch = self.run_cli("review-batch").data
        contact = batch["contacts"][0]
        url = contact["linkedin_url"]
        self.decide(contact, batch)
        self.run_cli(
            "update", "--url", url, "--channel", "unknown", "--previous-message", "unknown"
        )
        before = json.loads(self.registry.read_text())
        draft = self.run_cli("message", "--url", url, "--mark-sent").data
        self.assertTrue(draft["body"])
        self.assertTrue(draft["resume_link"])
        self.assertTrue(draft["send_recorded"])
        self.assertEqual(draft["sent_source"], "message_request")
        self.assertEqual(draft["sent_at_basis"], "request_recorded_at")
        rows = json.loads(self.registry.read_text())
        row = next(r for r in rows if r["linkedin_url"] == url)
        self.assertEqual(row["sent_at"], draft["sent_at"])
        self.assertEqual(row["previous_message"], "unknown")
        self.assertEqual(row["channel"], "unknown")
        self.assertEqual(
            [
                {k: v for k, v in r.items() if k != "company_outreach"}
                for r in rows
                if r["linkedin_url"] != url
            ],
            [r for r in before if r["linkedin_url"] != url],
        )
        saved = self.registry.read_bytes()
        self.assertEqual(
            json.loads(self.run_cli("message", "--url", url, "--mark-sent", code=1).stderr)["code"],
            "already_sent",
        )
        self.assertEqual(self.registry.read_bytes(), saved)

    def test_message_generation_failure_does_not_record_send(self):
        self.populate()
        batch = self.run_cli("review-batch").data
        contact = batch["contacts"][0]
        self.decide(contact, batch)
        parser, _ = cli.build_parser()
        args = parser.parse_args(
            [
                "--registry",
                str(self.registry),
                "message",
                "--url",
                contact["linkedin_url"],
                "--mark-sent",
            ]
        )
        before = self.registry.read_bytes()
        with (
            patch.dict(
                contacts.RESUMES, {contact["resume"]: Path(self.directory.name) / "missing.pdf"}
            ),
            patch.object(contacts, "save_registry") as save,
        ):
            with self.assertRaises(ValueError):
                contacts.execute(args)
            save.assert_not_called()
        self.assertEqual(self.registry.read_bytes(), before)
