"""Corroborated owner identity in exports without URL metadata (e.g. Safari HTML)."""

import json
from unittest.mock import patch

from career_agent import contacts
from tests.helpers import HTMLTestCase

URL = "https://www.linkedin.com/in/alice-example/"
OWNER = '<a aria-label="Alice Example" href="' + URL + '">Alice Example</a>'
CONTACT = '<a href="' + URL + 'overlay/contact-info/">Contact info</a>'
MARKER = '<div id="profileCardsActivityalice-example"><h2>Activity</h2></div>'
HTML = (
    '<!doctype html><meta charset="utf-8"><title>Alice Example | LinkedIn</title>'
    + OWNER
    + '<main><div id="fixtureTopcard"><h2>Alice Example</h2><p>Engineer</p>'
    + CONTACT
    + "</div>"
    + MARKER
    + "<section><h2>About</h2><p>Build applications.</p></section>"
    + "<section><h2>Experience</h2><p>Engineer at Example.</p></section></main>"
)


class TestProfileIdentity(HTMLTestCase):
    def test_owner_links_extract_identity_without_metadata_or_network(self):
        self.html.write_text(
            HTML + '<aside><a href="https://www.linkedin.com/in/other/">Other Person</a>'
            '<a href="https://www.linkedin.com/in/other/overlay/contact-info/">Contact info</a></aside>'
            '<a href><a href="https://[malformed"></a>'
            '<script>location.href="https://www.linkedin.com/in/fake/"</script>'
        )
        original = self.html.read_bytes()
        with patch("socket.create_connection") as network, patch("subprocess.run") as process:
            result = contacts.local_html_profile(self.html)
            network.assert_not_called()
            process.assert_not_called()
        self.assertEqual(result["linkedin_url"], URL)
        self.assertEqual(result["url_source"], "html_owner_links")
        self.assertEqual(result["url_evidence"]["profile_identifier"], "alice-example")
        self.assertEqual(result["name"], "Alice Example")
        self.assertFalse(result["live_verified"])
        self.assertEqual(self.html.read_bytes(), original)
        self.assertEqual(json.loads(self.registry.read_text()), [])

    def test_each_identity_signal_is_required(self):
        for signal in (OWNER, CONTACT, MARKER):
            with self.subTest(signal=signal):
                self.html.write_text(HTML.replace(signal, ""))
                with self.assertRaises(contacts.WorkflowError) as error:
                    contacts.local_html_profile(self.html)
                self.assertEqual(error.exception.code, "html_profile_mismatch")

    def test_conflicting_signals_or_explicit_url_never_write_registry(self):
        conflict = "https://www.linkedin.com/in/other/"
        variants = [
            HTML.replace(CONTACT, CONTACT.replace(URL, conflict)),
            HTML.replace(CONTACT, CONTACT + CONTACT.replace(URL, conflict)),
            HTML.replace(OWNER, OWNER + OWNER.replace(URL, conflict)),
            HTML.replace("profileCardsActivityalice-example", "profileCardsActivityother"),
            HTML.replace(
                CONTACT,
                CONTACT + '<span componentkey="ProfileVerificationTriggerRef-other"></span>',
            ),
            '<link rel="canonical" href="' + conflict + '">' + HTML,
        ]
        original = self.registry.read_bytes()
        for content in variants:
            with self.subTest(content=content[:100]):
                self.html.write_text(content)
                with self.assertRaises(contacts.WorkflowError) as error:
                    contacts.execute(
                        self.args(
                            "collect", str(self.html), "--role", "developer", "--resume", "fr"
                        )
                    )
                self.assertEqual(error.exception.code, "html_profile_mismatch")
                self.assertEqual(self.registry.read_bytes(), original)
        self.html.write_text(HTML)
        with self.assertRaises(contacts.WorkflowError):
            contacts.local_html_profile(self.html, conflict)
        self.assertEqual(
            contacts.local_html_profile(self.html, URL)["url_source"], "html_owner_links"
        )

    def test_recommendations_name_mismatch_and_hidden_signals_are_not_identity(self):
        for content in (
            HTML.replace('aria-label="Alice Example"', 'aria-label="Other Person"'),
            HTML.replace(OWNER, "<div hidden>" + OWNER + "</div>"),
            HTML.replace(CONTACT, "<template>" + CONTACT + "</template>"),
            HTML.replace(OWNER, "<script>" + OWNER + "</script>"),
            HTML.replace(URL, "https://www.linkedin.com.evil.example/in/alice-example/"),
            HTML.replace(CONTACT, "") + "<aside>" + CONTACT + "</aside>",
        ):
            with self.subTest(content=content[:100]):
                self.html.write_text(content)
                with self.assertRaises(contacts.WorkflowError):
                    contacts.local_html_profile(self.html)

    def test_metadata_keeps_precedence_when_corroborating_links_match(self):
        self.html.write_text('<link rel="canonical" href="' + URL + '">' + HTML)
        result = contacts.local_html_profile(self.html)
        self.assertEqual(result["url_source"], "html_metadata")
        self.assertIsNone(result["url_evidence"])
