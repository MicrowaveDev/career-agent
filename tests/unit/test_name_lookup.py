import unittest

from career_agent import name_lookup


class NameLookup(unittest.TestCase):
    def test_accents_case_punctuation_and_unicode(self):
        rows = [
            {"name": "José Example", "linkedin_url": "jose"},
            {
                "name": "\u0418\u0432\u0430\u043d \u041f\u0435\u0442\u0440\u043e\u0432",
                "linkedin_url": "ivan",
            },
        ]
        result = name_lookup.lookup(
            rows,
            [" JOSE  EXAMPLE ", "\u0438\u0432\u0430\u043d \u043f\u0435\u0442\u0440\u043e\u0432"],
        )
        self.assertEqual(result["counts"]["found"], 2)
        self.assertFalse(result["identity_verified"])

    def test_partial_names_initials_and_ambiguity(self):
        rows = [
            {"name": "Alice Lima"},
            {"name": "Alice Lopes"},
            {"name": "Morgan Felix Sam Example"},
        ]
        result = name_lookup.lookup(
            rows, ["Alice L.", "Morgan F.S. Example", "Morgan Example", "Alice Sample"]
        )
        self.assertEqual(
            [r["status"] for r in result["results"]],
            ["ambiguous", "possible_match", "possible_match", "not_found"],
        )
        self.assertEqual(len(result["results"][0]["matches"]), 2)
        self.assertEqual(result["not_found_names"], ["Alice Sample"])
        self.assertEqual(
            name_lookup.lookup([{"name": "Ana"}, {"name": "Ana"}], ["Ana"])["results"][0]["status"],
            "ambiguous",
        )
        self.assertEqual(
            name_lookup.lookup([{"name": "Joana Silva"}], ["Ana Silva"])["not_found_names"],
            ["Ana Silva"],
        )

    def test_invalid_queries(self):
        for names in ([], [""], ["..."], ["Ana", None], "Ana"):
            with self.subTest(names=names), self.assertRaises(ValueError):
                name_lookup.lookup([], names)
