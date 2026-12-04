import unittest

from career_agent import contacts

URL = "https://www.linkedin.com/in/test/"


def snapshot(about=None, experience=None):
    return {
        "source": "user_browser_dom",
        "linkedin_url": URL,
        "name": "Test",
        "captured_at": "2026-11-30T20:00:00Z",
        "evidence": {"top_card": "Test Engineer", "about": about, "experience": experience},
        "section_presence": {"about": True},
        "completeness": {},
    }


class CaptureQuality(unittest.TestCase):
    def test_quality_does_not_confuse_saved_header_with_sufficient_evidence(self):
        header = snapshot()
        quality = contacts.capture_quality(header)
        self.assertEqual(quality["status"], "partial")
        self.assertEqual({gap["field"] for gap in quality["gaps"]}, {"experience", "about"})
        self.assertEqual(
            contacts.capture_quality(snapshot("About", "Experience"))["status"], "sufficient"
        )

    def test_partial_html_stays_partial(self):
        value = snapshot(experience="Engineer")
        value["source"] = "user_saved_html"
        result = contacts.validate_snapshot(value)
        self.assertEqual(result["capture_quality"]["status"], "partial")
        self.assertEqual(
            result["capture_quality"]["gaps"], [{"field": "about", "state": "missing"}]
        )


if __name__ == "__main__":
    unittest.main()
