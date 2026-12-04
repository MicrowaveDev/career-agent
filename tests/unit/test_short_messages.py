import json
import unittest
from unittest.mock import patch

from career_agent import contacts
from tests.helpers import ROOT


class ShortMessages(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(
            contacts.CANDIDATE,
            {"name": "Candidate", "location": "Example City", "years_experience": 10},
            clear=True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_all_variants_handle_long_names_and_companies_without_truncating(self):
        templates = json.loads((ROOT / "messages.json").read_text())
        texts = set()
        for role, resumes in templates.items():
            for resume, template in resumes.items():
                with self.subTest(role=role, resume=resume):
                    for name, company in [
                        ("Alex", "Example Inc"),
                        ("Alex " + "Longname " * 80, "Very Long Company " * 80),
                        ("Longname" * 100, "Company" * 100),
                    ]:
                        body, mode = contacts.render_outreach_message(
                            template, {"name": name, "company": {"name": company}}, short=True
                        )
                        self.assertLessEqual(len(body), 300)
                        self.assertTrue(body.endswith("Let's connect."))
                        self.assertIn("remote", body)
                        self.assertIn("hybrid in Example City", body)
                        self.assertNotIn("{", body)
                    body, _ = contacts.render_outreach_message(
                        template, {"name": "Alex", "company": {"name": "Example Inc"}}, short=True
                    )
                    texts.add(body)
                    full, _ = contacts.render_outreach_message(
                        template, {"name": "Alex", "company": {"name": "Example Inc"}}
                    )
                    self.assertIn("I've attached my CV.", full)
        self.assertEqual(len(texts), 12)

    def test_too_long_template_fails_instead_of_cutting_text(self):
        with self.assertRaisesRegex(ValueError, "exceeds 300"):
            contacts.render_outreach_message(
                {"short_body": "x" * 301}, {"name": "Alex"}, short=True
            )
