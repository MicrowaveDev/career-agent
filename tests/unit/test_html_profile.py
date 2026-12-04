import hashlib
import json
from unittest.mock import patch

from career_agent import contacts
from tests.fixtures.html import PROFILE_HTML as FIXTURE
from tests.fixtures.html import PROFILE_URL as URL
from tests.helpers import HTMLTestCase


class TestSavedHTML(HTMLTestCase):
    def test_extracts_sections_without_executing_or_fetching(self):
        before = self.html.read_bytes()
        with patch("socket.create_connection") as rpc, patch("subprocess.run") as process:
            result = contacts.execute(self.args("profile", "--html", str(self.html)))
            rpc.assert_not_called()
            process.assert_not_called()
        self.assertEqual(result["name"], "Alice Example")
        self.assertEqual(result["linkedin_url"], URL)
        self.assertEqual(result["source"], "user_saved_html")
        self.assertIn("Vue & Node.js", result["evidence"]["about"])
        self.assertIn("Example - Present", result["evidence"]["experience"])
        self.assertNotIn("Another person", result["evidence"]["top_card"])
        self.assertNotIn("do not run", json.dumps(result))
        self.assertEqual(result["capture_quality"]["status"], "sufficient")
        self.assertEqual(result["html_sha256"], hashlib.sha256(before).hexdigest())
        self.assertFalse(result["live_verified"])
        self.assertNotIn("role", result)
        self.assertEqual(result["channel"], "unknown")
        self.assertEqual(self.html.read_bytes(), before)
        self.assertEqual(json.loads(self.registry.read_text()), [])

    def test_modern_topcard_h2_and_div_sections(self):
        self.html.write_text(
            '''<link rel="canonical" href="'''
            + URL
            + """"><main>
<div id="fixtureTopcard"><h2>Alice Example</h2><p>Engineer</p></div>
<div id="profileCardsAboutOnly123"><h2>About</h2><p>Build applications.</p></div>
<div id="profileCardsExperienceOnly123"><h2>Experience</h2><p>Current engineer.</p></div></main>"""
        )
        result = contacts.local_html_profile(self.html)
        self.assertEqual(result["name"], "Alice Example")
        self.assertIn("Current engineer", result["evidence"]["experience"])
        self.assertEqual(result["capture_quality"]["status"], "sufficient")

    def test_url_mismatch_and_conflicting_metadata_never_save(self):
        before = self.registry.read_bytes()
        with self.assertRaises(contacts.WorkflowError) as error:
            contacts.execute(
                self.args(
                    "collect",
                    "--html",
                    str(self.html),
                    "--url",
                    "https://www.linkedin.com/in/bob/",
                    "--role",
                    "hr",
                    "--resume",
                    "fr",
                )
            )
        self.assertEqual(error.exception.code, "html_profile_mismatch")
        self.assertEqual(self.registry.read_bytes(), before)
        self.html.write_text(
            FIXTURE.replace(
                'property="og:url" content="' + URL,
                'property="og:url" content="https://www.linkedin.com/in/bob/',
            )
        )
        with self.assertRaises(contacts.WorkflowError):
            contacts.local_html_profile(self.html, URL)

    def test_metadata_missing_requires_explicit_url(self):
        self.html.write_text(
            FIXTURE.replace('<link rel="canonical" href="' + URL + '">', "").replace(
                '<meta property="og:url" content="' + URL + '">', ""
            )
        )
        with self.assertRaises(contacts.WorkflowError):
            contacts.local_html_profile(self.html)
        result = contacts.local_html_profile(self.html, URL)
        self.assertEqual(result["url_source"], "user_supplied")
        self.assertTrue(any("supplied by the user" in w for w in result["warnings"]))

    def test_missing_and_collapsed_sections_remain_unknown(self):
        self.html.write_text(
            '<link rel="canonical" href="'
            + URL
            + '"><main><section><h1>Alice</h1><p>Engineer</p></section><section><h2>About</h2><p>Short ... see more</p></section></main>'
        )
        result = contacts.local_html_profile(self.html)
        self.assertIsNone(result["evidence"]["experience"])
        self.assertEqual(result["completeness"]["about"]["status"], "collapsed")
        self.assertEqual(result["capture_quality"]["status"], "partial")
        self.assertTrue(any("not evidence of absence" in w for w in result["warnings"]))

    def test_rejects_login_search_ambiguous_names_and_non_html(self):
        for content in [
            FIXTURE.replace(URL, "https://www.linkedin.com/authwall"),
            "<main><h1>Sign in</h1></main>",
            "<main><h1>Alice</h1><h1>Bob</h1></main>",
            "<html><p>Search results</p></html>",
        ]:
            with self.subTest(content=content[:40]):
                self.html.write_text(content)
                with self.assertRaises(ValueError):
                    contacts.local_html_profile(self.html, URL)
        bad = self.root / "saved.mhtml"
        bad.write_text(FIXTURE)
        with self.assertRaises(ValueError):
            contacts.local_html_profile(bad, URL)

    def test_no_default_browser_read_or_overwrite_of_source(self):
        with patch("socket.create_connection") as rpc:
            with self.assertRaises(contacts.WorkflowError) as error:
                contacts.execute(self.args("profile"))
            self.assertEqual(error.exception.code, "profile_input_required")
            rpc.assert_not_called()
        before = self.html.read_bytes()
        with self.assertRaises(ValueError):
            contacts.execute(
                self.args("profile", "--html", str(self.html), "--output", str(self.html))
            )
        self.assertEqual(self.html.read_bytes(), before)
