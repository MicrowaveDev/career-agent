import json
import subprocess
import sys
from unittest.mock import patch

from career_agent import contacts
from tests.fixtures.html import PROFILE_HTML as FIXTURE
from tests.fixtures.html import PROFILE_URL as URL
from tests.helpers import HTMLTestCase


class TestProfileRoundtrip(HTMLTestCase):
    def test_profile_save_and_collect_roundtrip_preserves_source(self):
        output = self.root / "snapshot.json"
        subprocess.run(
            [
                sys.executable,
                str(contacts.BASE / "contacts.py"),
                "--registry",
                str(self.registry),
                "profile",
                "--html",
                str(self.html),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        result = contacts.execute(
            self.args(
                "save-profile",
                "--file",
                str(output),
                "--url",
                URL,
                "--role",
                "developer",
                "--resume",
                "fr",
            )
        )
        self.assertTrue(result["created"])
        row = json.loads(self.registry.read_text())[0]
        self.assertEqual(row["review_status"], "pending")
        self.assertEqual(row["profile_snapshot"]["source"], "user_saved_html")
        self.assertEqual(row["profile_snapshot"]["html_file"], str(self.html.resolve()))
        with patch("socket.create_connection") as rpc:
            result = contacts.execute(
                self.args(
                    "collect",
                    "--html",
                    str(self.html),
                    "--url",
                    URL,
                    "--role",
                    "developer",
                    "--resume",
                    "fr",
                )
            )
            rpc.assert_not_called()
        self.assertFalse(result["created"])
        self.assertEqual(len(json.loads(self.registry.read_text())), 1)


class TestCollectHTML(HTMLTestCase):
    def linked(self, *extra):
        company = '<a href="https://www.linkedin.com/company/acme/?trk=profile"><p>Senior Engineer</p><p>Acme · Full-time</p><p>Jan 2025 – Present · 2 years</p></a>'
        old = '<a href="https://www.linkedin.com/company/old/"><p>Engineer</p><p>Old Company</p><p>Jan 2020 – Dec 2024</p></a>'
        text = FIXTURE.replace(
            "<p>Engineer at Example - Present</p>", old + company + "".join(extra)
        )
        # An activity link is not a current employment source.
        text = text.replace(
            "<aside>",
            '<aside><a href="https://www.linkedin.com/company/noise/"><p>CEO</p><p>Noise</p><p>Jan 2025 – Present</p></a>',
        )
        self.html.write_text(text)

    def test_one_call_infers_url_company_and_saves_full_evidence(self):
        self.linked()
        with patch("socket.create_connection") as rpc:
            args = self.args(
                "collect", "--html", str(self.html), "--role", "developer", "--resume", "fr"
            )
            result = contacts.execute(args)
            rpc.assert_not_called()
        contact = result["contact"]
        self.assertEqual(contact["linkedin_url"], URL)
        self.assertEqual(contact["company"]["name"], "Acme")
        self.assertEqual(
            contact["company"]["linkedin_url"], "https://www.linkedin.com/company/acme/"
        )
        self.assertEqual(contact["company"]["job_title"], "Senior Engineer")
        self.assertNotIn("website", contact["company"])
        self.assertEqual(result["collection"]["company"], "extracted_from_current_experience")
        self.assertEqual(len(contact["profile_snapshot"]["current_positions"]), 1)
        self.assertEqual(contact["review_status"], "pending")
        self.assertIsNone(contact["sent_at"])
        self.assertEqual(json.loads(self.registry.read_text())[0], contact)

    def test_grouped_experience_never_saves_employment_type_as_company(self):
        grouped = """<div><a href="https://www.linkedin.com/company/acme/">
<p>Example Consulting</p><p>6 years</p></a><ul><li>
<a href="https://www.linkedin.com/company/acme/">
<p>Principal Engineer</p><p>Полный рабочий день</p>
<p>Jan 2026 – Present · 1 year</p><p>Example City</p></a>
</li><li><a href="https://www.linkedin.com/company/acme/">
<p>Senior Engineer</p><p>Полный рабочий день</p>
<p>Jan 2020 – Dec 2025 · 6 years</p></a></li></ul></div>"""
        self.html.write_text(FIXTURE.replace("<p>Engineer at Example - Present</p>", grouped))
        result = contacts.execute(
            self.args("collect", str(self.html), "--role", "developer", "--resume", "pr")
        )
        self.assertNotIn("company", result["contact"])
        self.assertEqual(result["contact"]["profile_snapshot"]["current_positions"], [])
        self.assertEqual(
            result["collection"]["company"], "grouped_experience_requires_explicit_company"
        )
        self.assertIn("company.name", result["collection"]["unknown_fields"])
        self.assertNotIn("company", json.loads(self.registry.read_text())[0])
        self.assertIn(
            "Example Consulting", result["contact"]["profile_snapshot"]["evidence"]["experience"]
        )
        # Explicit review/collector choice can still use the observed group company.
        result = contacts.execute(
            self.args(
                "collect",
                str(self.html),
                "--role",
                "developer",
                "--resume",
                "pr",
                "--company",
                "Example Consulting",
            )
        )
        self.assertEqual(result["contact"]["company"]["name"], "Example Consulting")
        self.assertFalse(result["created"])

    def test_unresolved_grouped_role_blocks_inference_from_another_current_role(self):
        grouped = '<a href="https://www.linkedin.com/company/other/"><p>Staff Engineer</p><p>Full-time</p><p>Jan 2026 – Present · 1 year</p></a>'
        self.linked(grouped)
        result = contacts.execute(
            self.args("collect", str(self.html), "--role", "developer", "--resume", "pr")
        )
        self.assertNotIn("company", result["contact"])
        snapshot = result["contact"]["profile_snapshot"]
        self.assertEqual(len(snapshot["current_positions"]), 1)
        self.assertEqual(snapshot["company_extraction_gaps"][0]["job_title"], "Staff Engineer")
        self.assertEqual(
            result["collection"]["company"], "grouped_experience_requires_explicit_company"
        )

    def test_multiple_current_jobs_are_preserved_without_choosing_company(self):
        self.linked(
            '<a href="https://www.linkedin.com/company/other/"><p>Consultant</p><p>Other</p><p>Jan 2026 – Present</p></a>'
        )
        result = contacts.execute(
            self.args("collect", "--html", str(self.html), "--role", "developer", "--resume", "pr")
        )
        self.assertNotIn("company", result["contact"])
        self.assertEqual(result["collection"]["company"], "multiple_current_positions")
        self.assertEqual(len(result["contact"]["profile_snapshot"]["current_positions"]), 2)

    def test_same_company_enrichment_preserves_website_notes_and_review(self):
        self.linked()
        result = contacts.execute(
            self.args("collect", "--html", str(self.html), "--role", "developer", "--resume", "fr")
        )
        row = result["contact"]
        row["company"]["website"] = "https://acme.example/"
        row["company"]["relationship"] = "employer"
        row["notes"] = "Manually verified recruiting context"
        row["review_status"] = "approved"
        row["review_batch_id"] = "independent-test-batch"
        row["review"] = {
            "reviewer": "independent",
            "reason": "Reviewed evidence",
            "at": contacts.now(),
        }
        self.registry.write_text(json.dumps([row]))
        result = contacts.execute(
            self.args("collect", "--html", str(self.html), "--role", "developer", "--resume", "fr")
        )
        self.assertFalse(result["created"])
        self.assertEqual(result["contact"]["company"]["website"], "https://acme.example/")
        self.assertEqual(result["contact"]["company"]["relationship"], "employer")
        self.assertEqual(result["contact"]["notes"], row["notes"])
        self.assertEqual(result["contact"]["review_status"], "approved")

    def test_company_conflict_requires_explicit_override(self):
        self.linked()
        contacts.execute(
            self.args(
                "collect",
                "--html",
                str(self.html),
                "--role",
                "developer",
                "--resume",
                "fr",
                "--company",
                "Client selected by agent",
            )
        )
        result = contacts.execute(
            self.args("collect", "--html", str(self.html), "--role", "developer", "--resume", "fr")
        )
        self.assertEqual(result["contact"]["company"]["name"], "Client selected by agent")
        self.assertEqual(
            result["collection"]["company"], "existing_company_conflict_requires_explicit_override"
        )

    def test_missing_metadata_requires_url_and_does_not_save(self):
        self.html.write_text(
            FIXTURE.replace('<link rel="canonical" href="' + URL + '">', "").replace(
                '<meta property="og:url" content="' + URL + '">', ""
            )
        )
        with self.assertRaises(contacts.WorkflowError) as error:
            contacts.execute(
                self.args("collect", "--html", str(self.html), "--role", "hr", "--resume", "fr")
            )
        self.assertEqual(error.exception.code, "html_profile_mismatch")
        self.assertEqual(json.loads(self.registry.read_text()), [])

    def test_collect_infers_url_and_imports_above_former_cap(self):
        self.registry.write_text(
            json.dumps(
                [
                    {
                        "linkedin_url": "https://www.linkedin.com/in/p-%d/" % i,
                        "name": "Existing",
                        "role": "hr",
                        "resume": "fr",
                        "added_at": contacts.now(),
                        "sent_at": None,
                    }
                    for i in range(50)
                ]
            )
        )
        result = contacts.execute(
            self.args("collect", "--html", str(self.html), "--role", "hr", "--resume", "fr")
        )
        self.assertTrue(result["created"])
        self.assertEqual(result["contact"]["linkedin_url"], URL)
        self.assertFalse(result["daily_quota"]["enabled"])
        self.assertEqual(len(json.loads(self.registry.read_text())), 51)
