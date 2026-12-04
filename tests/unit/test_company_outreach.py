import unittest

from career_agent import company_outreach as company


class CompanyIdentity(unittest.TestCase):
    def test_conservative_company_identity(self):
        self.assertTrue(company.same_company({"name": " Example  Inc "}, {"name": "example inc"}))
        self.assertFalse(company.same_company({"name": "Example"}, {"name": "Example Inc"}))
        self.assertFalse(company.same_company(None, None))
        self.assertFalse(company.same_company({"name": "Freelancer"}, {"name": "Freelancer"}))
        self.assertFalse(
            company.same_company(
                {"name": "Same", "linkedin_url": "https://www.linkedin.com/company/one/"},
                {"name": "Same", "linkedin_url": "https://www.linkedin.com/company/two/"},
            )
        )
        self.assertTrue(
            company.same_company(
                {"name": "Old", "linkedin_url": "https://www.linkedin.com/company/one/"},
                {"name": "New", "linkedin_url": "https://www.linkedin.com/company/one/?trk=x"},
            )
        )
        # A common website/domain is not sufficient to merge different primary companies.
        self.assertFalse(
            company.same_company(
                {"name": "Agency", "website": "https://example.com"},
                {"name": "Client", "website": "https://example.com"},
            )
        )

    def test_sent_company_stays_with_original_employer_and_rebuild_clears_stale(self):
        rows = [
            {
                "name": "Sent",
                "linkedin_url": "sent",
                "sent_at": "2026-12-01T10:00:00Z",
                "company": {"name": "New"},
                "sent_company": {"name": "Old"},
            },
            {
                "name": "Old colleague",
                "linkedin_url": "old",
                "sent_at": None,
                "company": {"name": "Old"},
            },
            {
                "name": "New colleague",
                "linkedin_url": "new",
                "sent_at": None,
                "company": {"name": "New"},
            },
        ]
        company.refresh(rows)
        self.assertTrue(company.contacted(rows[1]))
        self.assertFalse(company.contacted(rows[2]))
        rows[1]["company"] = {"name": "Other"}
        company.refresh(rows)
        self.assertFalse(company.contacted(rows[1]))
        self.assertEqual(company.refresh(rows), 0)
