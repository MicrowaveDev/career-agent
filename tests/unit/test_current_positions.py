"""Employment labels in grouped roles are not company names."""

import unittest

from career_agent.html_profile import SavedHTML, current_positions


def positions(company):
    parser = SavedHTML()
    parser.feed(
        '<section><a href="https://www.linkedin.com/company/example/">'
        "<p>Principal Engineer</p><p>" + company + "</p>"
        "<p>Jan 2026 – Present · 1 year</p><p>Example City</p></a></section>"
    )
    parser.close()
    return current_positions(parser.root)


class TestCurrentPositions(unittest.TestCase):
    def test_employment_labels_are_rejected_across_export_languages(self):
        for label in (
            "Полный рабочий день",
            "Неполный рабочий день",
            "Частичная занятость",
            "Контракт",
            "Full-time",
            "Full‑time",
            "PART-TIME",
            "Self-employed",
            "Internship",
            "Tempo integral",
            "Tempo parcial",
            "Autônomo",
            "Estágio",
            " Full-time · 2 years ",
        ):
            with self.subTest(label=label):
                self.assertEqual(positions(label), [])

    def test_actual_companies_and_inline_employment_type_still_work(self):
        for name, expected in (
            ("Example Consulting", "Example Consulting"),
            ("Example Consulting · Full-time", "Example Consulting"),
            ("Full-Time Labs", "Full-Time Labs"),
            ("Contract Solutions", "Contract Solutions"),
        ):
            with self.subTest(name=name):
                result = positions(name)
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["company_name"], expected)
                self.assertEqual(result[0]["job_title"], "Principal Engineer")
