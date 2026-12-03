import json
from pathlib import Path

from tests.helpers import CONTACT_URL as URL
from tests.helpers import RegistryTestCase


class TestCompanies(RegistryTestCase):
    def test_company_enrichment_preserves_review_for_same_employer(self):
        self.populate()
        batch = self.run_cli("review-batch").data
        record = batch["contacts"][0]
        self.decide(record, batch)
        stored = json.loads(self.registry.read_text())
        stored[0]["company"] = "Example Inc"  # Existing legacy data remains readable.
        self.registry.write_text(json.dumps(stored))
        company = {
            "name": "Example Inc",
            "website": "https://example.com/",
            "relationship": "employer",
            "job_title": "Engineer",
            "checked_at": "2026-11-30T18:00:00Z",
            "sources": [record["linkedin_url"], "https://example.com/about"],
        }
        client = {
            "name": "Client",
            "website": None,
            "relationship": "client",
            "checked_at": "2026-11-30T18:00:00Z",
            "sources": [record["linkedin_url"]],
        }
        payload = {
            "contacts": [
                {"url": record["linkedin_url"], "company": company, "other_companies": [client]}
            ]
        }
        path = Path(self.directory.name) / "companies.json"
        path.write_text(json.dumps(payload))
        result = self.run_cli("company-enrich", "--file", str(path), "--summary").data
        self.assertEqual(result["updated_count"], 1)
        self.assertEqual(result["review_invalidated_count"], 0)
        self.assertEqual(result["website_known_count"], 1)
        view = self.run_cli("get", "--url", record["linkedin_url"]).data
        self.assertEqual(view["review_status"], "approved")
        self.assertEqual(view["company"], company)
        self.assertEqual(view["other_companies"], [client])
        self.assertEqual(json.loads(self.registry.read_text())[1:], stored[1:])
        self.run_cli("update", "--url", record["linkedin_url"], "--company", "Example Inc")
        view = self.run_cli("get", "--url", record["linkedin_url"]).data
        self.assertEqual(view["company"]["website"], "https://example.com/")
        self.assertEqual(view["review_status"], "approved")
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", record["linkedin_url"], "--company", "Client", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertIn(
            " at Example Inc", self.run_cli("message", "--url", record["linkedin_url"]).data["body"]
        )
        payload["contacts"][0]["company"]["name"] = "New Employer"
        path.write_text(json.dumps(payload))
        result = self.run_cli("company-enrich", "--file", str(path), "--summary").data
        self.assertEqual(result["review_invalidated_count"], 1)
        self.assertEqual(result["pending_urls"], [record["linkedin_url"]])

    def test_company_batch_validation_is_atomic(self):
        records = self.populate(2)
        valid = {
            "name": "Example Inc",
            "website": "https://example.com/",
            "checked_at": "2026-11-30T18:00:00Z",
            "sources": [records[0]["linkedin_url"]],
        }
        path = Path(self.directory.name) / "companies.json"
        before = self.registry.read_bytes()
        for invalid in (
            dict(valid, website="javascript:alert(1)"),
            dict(valid, sources=[]),
            dict(valid, linkedin_url=records[1]["linkedin_url"]),
            dict(valid, invented_field="value"),
        ):
            path.write_text(
                json.dumps(
                    {
                        "contacts": [
                            {"url": records[0]["linkedin_url"], "company": valid},
                            {"url": records[1]["linkedin_url"], "company": invalid},
                        ]
                    }
                )
            )
            self.run_cli("company-enrich", "--file", str(path), code=1)
            self.assertEqual(self.registry.read_bytes(), before)
        path.write_text(
            json.dumps(
                {
                    "contacts": [
                        {
                            "url": records[0]["linkedin_url"],
                            "company": valid,
                            "other_companies": [valid],
                        }
                    ]
                }
            )
        )
        self.run_cli("company-enrich", "--file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_company_file_input_keeps_enriched_object(self):
        company = {
            "name": "School",
            "website": None,
            "linkedin_url": "https://linkedin.com/school/example/?trk=test",
            "checked_at": "2026-11-30T18:00:00Z",
            "sources": ["https://example.edu/"],
        }
        path = Path(self.directory.name) / "company.json"
        path.write_text(json.dumps(company))
        added = self.run_cli(
            "add",
            "--url",
            URL,
            "--name",
            "Example",
            "--role",
            "developer",
            "--resume",
            "fr",
            "--company-file",
            str(path),
        ).data
        self.assertEqual(
            added["company"]["linkedin_url"], "https://www.linkedin.com/school/example/"
        )
        self.assertIsNone(added["company"]["website"])
        before = self.registry.read_bytes()
        self.run_cli(
            "update", "--url", URL, "--company", "Conflicting", "--company-file", str(path), code=1
        )
        self.assertEqual(self.registry.read_bytes(), before)
