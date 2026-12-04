import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from career_agent import company_context, contacts
from tests.fixtures.html import PROFILE_URL as URL
from tests.helpers import CompanyReviewFixture, RegistryTestCase


class TestCompanyReview(RegistryTestCase):
    def setUp(self):
        super().setUp()
        self.fixture = CompanyReviewFixture(self.root)

    def test_explicit_sent_html_refresh_preserves_send_metadata(self):
        snapshot = self.fixture.snapshot(False)
        decision = self.fixture.review(snapshot, scope="unknown")
        self.fixture.apply(decision)
        contacts.execute(self.fixture.args("mark-sent", URL, "--source", "message_request"))
        before = json.loads(self.fixture.registry.read_text())[0]
        with self.assertRaisesRegex(ValueError, "refresh-sent"):
            self.fixture.apply(decision)
        path = self.root / "review.json"
        path.write_text(json.dumps(decision))
        result = contacts.execute(
            self.fixture.args(
                "save-profile",
                "--file",
                str(self.fixture.snapshot_file),
                "--url",
                URL,
                "--review-file",
                str(path),
                "--refresh-sent",
            )
        )
        after = json.loads(self.fixture.registry.read_text())[0]
        self.assertTrue(result["review_applied"])
        self.assertEqual(after["review_status"], "approved")
        for key in (
            "sent_at",
            "sent_source",
            "sent_at_basis",
            "send_recorded_at",
            "sent_company",
            "previous_message",
            "channel",
        ):
            self.assertEqual(after.get(key), before.get(key))
        raw = self.fixture.registry.read_bytes()
        with self.assertRaisesRegex(ValueError, "requires --review-file"):
            contacts.execute(
                self.fixture.args(
                    "save-profile",
                    "--file",
                    str(self.fixture.snapshot_file),
                    "--url",
                    URL,
                    "--refresh-sent",
                )
            )
        self.assertEqual(self.fixture.registry.read_bytes(), raw)

    def test_company_parser_reads_local_text_and_observed_links_only(self):
        with patch("subprocess.run") as process:
            evidence = company_context.company_html(self.fixture.company, contacts.now)
            process.assert_not_called()
        self.assertIn("Senior Node.js Engineer", evidence["text"])
        self.assertNotIn("doNotExecute", evidence["text"])
        self.assertEqual(evidence["links"][0]["url"], "https://acme.example/jobs/123")
        self.assertFalse(evidence["live_verified"])
        with self.assertRaises(ValueError):
            company_context.company_html(self.fixture.profile, contacts.now)

    def test_export_creates_clean_context_task_without_importing(self):
        before = self.fixture.registry.read_bytes()
        folder = self.root / "package"
        args = self.fixture.args(
            "profile",
            "--html",
            str(self.fixture.profile),
            "--company-html",
            str(self.fixture.company),
            "--export-review",
            str(folder),
            "--summary",
        )
        result = contacts.execute(args)
        data = contacts.output_data(args, result)
        action = contacts.next_action(args, result)
        self.assertEqual(action["type"], "subagent")
        self.assertIn("--review-file", action["apply_argv"])
        template = json.loads((folder / "review.json").read_text())
        self.assertIsNone(template["reviewer"])
        self.assertIsNone(template["recruiting_scope"])
        self.assertTrue(Path(data["review_package"]["snapshot_file"]).is_file())
        self.assertEqual(self.fixture.registry.read_bytes(), before)

    def test_company_context_is_saved_with_review_priority_in_one_write(self):
        snapshot = self.fixture.snapshot()
        decision = self.fixture.review(snapshot)
        decision["company_assessment"] = self.fixture.assessment(snapshot)
        with patch.object(contacts, "save_registry", wraps=contacts.save_registry) as save:
            result = self.fixture.apply(decision)
        self.assertEqual(save.call_count, 1)
        row = result["contact"]
        self.assertTrue(result["review_applied"])
        self.assertEqual(row["review_status"], "approved")
        self.assertEqual(row["review"]["recruiting_scope"], "company_context")
        self.assertEqual(row["priority"], 2)
        self.assertEqual(row["company_assessment"]["reviewer"], "company-agent")
        self.assertIsNone(row["sent_at"])
        self.assertEqual(row["channel"], "unknown")
        self.assertEqual(
            contacts.execute(self.fixture.args("top"))["contacts"][0]["linkedin_url"], URL
        )

    def test_invalid_or_unanalysed_company_context_never_writes(self):
        snapshot = self.fixture.snapshot()
        base = self.fixture.review(snapshot)
        bad = []
        bad.append(dict(base, recruiting_scope="unknown"))
        missing = deepcopy(base)
        missing["company_assessment"] = self.fixture.assessment(snapshot)
        missing["company_assessment"]["reviewer"] = "profile-agent"
        bad.append(missing)
        quote = deepcopy(base)
        quote["company_assessment"] = self.fixture.assessment(snapshot)
        quote["company_assessment"]["observed_vacancies"][0]["evidence_quote"] = (
            "Invented React vacancy that does not exist"
        )
        bad.append(quote)
        link = deepcopy(base)
        link["company_assessment"] = self.fixture.assessment(snapshot)
        link["company_assessment"]["observed_vacancies"][0]["url"] = "https://fake.example/job"
        bad.append(link)
        stale = deepcopy(base)
        stale["company_assessment"] = self.fixture.assessment(snapshot)
        stale["company_assessment"]["source_hashes"] = ["stale"]
        bad.append(stale)
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.fixture.apply(value)
            self.assertEqual(json.loads(self.fixture.registry.read_text()), [])

    def test_clear_scope_skips_company_subagent_and_missing_company_html_stays_unknown(self):
        snapshot = self.fixture.snapshot()
        decision = self.fixture.review(snapshot, scope="clear")
        result = self.fixture.apply(decision)
        self.assertNotIn("company_assessment", result["contact"])
        self.fixture.registry.write_text("[]\n")
        snapshot = self.fixture.snapshot(False)
        decision = self.fixture.review(snapshot, scope="unknown")
        decision["priority"] = 3
        result = self.fixture.apply(decision)
        self.assertEqual(result["contact"]["review"]["recruiting_scope"], "unknown")
        self.assertNotIn("company_assessment", result["contact"])

    def test_incomplete_review_rejected_and_skipped_needs_no_priority(self):
        snapshot = self.fixture.snapshot(False)
        decision = self.fixture.review(snapshot, scope="unknown")
        decision["priority"] = None
        with self.assertRaises(ValueError):
            self.fixture.apply(decision)
        self.assertEqual(json.loads(self.fixture.registry.read_text()), [])
        decision["decision"] = "skipped"
        result = self.fixture.apply(decision)
        self.assertEqual(result["contact"]["review_status"], "skipped")
        self.assertNotIn("priority", result["contact"])

    def test_collect_review_file_can_import_without_manual_role_resume(self):
        snapshot = self.fixture.snapshot(False)
        decision = self.fixture.review(snapshot, scope="unknown")
        path = self.root / "review.json"
        path.write_text(json.dumps(decision))
        result = contacts.execute(
            self.fixture.args(
                "collect", "--html", str(self.fixture.profile), "--review-file", str(path)
            )
        )
        self.assertTrue(result["created"])
        self.assertEqual(result["contact"]["role"], "hr")
        self.assertEqual(result["contact"]["resume"], "bn")
