"""CLI contract checks; all writes go to a temporary registry."""

import itertools
import os
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stderr

import contacts

SCRIPT = Path(__file__).with_name("contacts.py")
URL = "https://www.linkedin.com/in/Example-Person/"


class ContactsCLI(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.registry = Path(self.directory.name) / "contacts.json"
        self.registry.write_text("[]\n", encoding="utf-8")
        config = Path(self.directory.name) / "config.json"
        resumes = {}
        for code in ("bn", "fr", "pr", "ai"):
            pdf = config.parent / (code + ".pdf")
            pdf.write_bytes(b"%PDF-1.4 test fixture")
            resumes[code] = {"pdf": str(pdf)}
        config.write_text(json.dumps({"candidate": {"name": "Candidate", "location": "Example City", "years_experience": 10}, "resumes": resumes}))
        self.environment = dict(os.environ, CAREER_AGENT_CONFIG=str(config))

    def run_cli(self, *args, code=0):
        result = subprocess.run([sys.executable, str(SCRIPT), "--registry", str(self.registry), *args],
                                text=True, capture_output=True, env=self.environment)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            error = json.loads(result.stderr)
            self.assertFalse(error["ok"])
            self.assertIn("next_action", error)
        elif args[0] not in ("help", "--help") and not any(flag in args for flag in ("--text", "--script")) and not ("--format" in args and args[args.index("--format") + 1] == "agent"):
            envelope = json.loads(result.stdout)
            self.assertTrue(envelope["ok"])
            self.assertIn("code", envelope)
            self.assertIn("next_action", envelope)
            # Test helpers expose data; every real invocation above validates the envelope.
            result.stdout = json.dumps(envelope["data"])
        return result

    def add_contact(self):
        return json.loads(self.run_cli("add", "--url", "http://linkedin.com/in/Example-Person?trk=test#about",
                                       "--name", "Example Person", "--role", "hr", "--resume", "bn").stdout)

    def populate(self, count=10):
        for index in range(count):
            self.run_cli("add", "--url", "linkedin.com/in/person-%s" % index,
                         "--name", "Alex", "--company", "Example Inc", "--role", "hr", "--resume", "bn",
                         "--channel", "direct", "--previous-message", "not_found")
        return json.loads(self.run_cli("list").stdout)

    def decide(self, contact, batch, decision="approved", *extra):
        return json.loads(self.run_cli("review", "--url", contact["linkedin_url"],
                                       "--batch-id", batch["batch_id"], "--decision", decision,
                                       "--reviewer", "/root/contact-review", "--reason", "Profile evidence reviewed; suitable priority", "--role", contact["role"], "--resume", contact["resume"], "--priority", "3", *extra).stdout)

    def test_offline_batch_save_is_atomic_and_close_is_rejected(self):
        root = Path(self.directory.name)
        folder = root / "tabs"
        folder.mkdir()
        tabs, rows = [], []
        for index in range(2):
            url = "https://www.linkedin.com/in/batch-%s/" % index
            path = folder / (str(index) + ".json")
            snapshot = {"source": "user_browser_dom", "linkedin_url": url, "name": "Person", "captured_at": contacts.now(),
                        "evidence": {"top_card": "Person Engineer", "about": "About", "experience": "Engineer"}}
            path.write_text(json.dumps(snapshot))
            tabs.append({"requested_url": url, "status": "captured", "snapshot_file": str(path), "observed_profile": contacts.observed_profile(snapshot)})
            rows.append({"url": url, "role": "developer", "resume": "fr", "company": {"name": "Example"}})
        manifest, decisions = root / "tabs.json", root / "classifications.json"
        manifest.write_text(json.dumps({"owner": "career-agent/import", "tabs": tabs}))
        rows[1]["role"] = "wrong"
        decisions.write_text(json.dumps({"profiles": rows}))
        before = self.registry.read_bytes()
        error = json.loads(self.run_cli("save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), code=1).stderr)
        self.assertIn("profiles[1]", error["message"])
        self.assertEqual(self.registry.read_bytes(), before)
        rows.pop()
        decisions.write_text(json.dumps({"profiles": rows}))
        self.run_cli("save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        rows.append({"url": tabs[1]["requested_url"], "role": "hr", "resume": "bn"})
        decisions.write_text(json.dumps({"profiles": rows}))
        error = json.loads(self.run_cli("save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), "--close", code=2).stderr)
        self.assertEqual(error["code"], "invalid_arguments")
        self.assertEqual(self.registry.read_bytes(), before)
        # Exercise main's JSON serialization in a real subprocess, without browser access.
        actual = json.loads(self.run_cli("save-profiles", "--manifest", str(manifest), "--decisions", str(decisions), "--summary").stdout)
        self.assertEqual(actual["saved_count"], 2)
        self.assertEqual(actual["created_count"], 2)
        self.assertEqual(actual["review_invalidated_count"], 0)
        self.assertEqual(len(actual["contacts"]), 2)
        self.assertEqual(actual["review_queue"]["unassigned_pending_count"], 2)
        self.assertTrue(all("profile_snapshot" not in row for row in actual["contacts"]))
        self.assertNotIn("cleanup", actual)  # --close was not requested.

    def test_export_review_package_has_all_evidence_and_executable_template(self):
        records = self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        self.decide(records[0], batch)
        folder = Path(self.directory.name) / "review-package"
        result = json.loads(self.run_cli("review-batch", "--batch-id", batch["batch_id"], "--export", str(folder), "--summary").stdout)
        package = result["review_package"]
        task = Path(package["task_file"]).read_text()
        self.assertIn('"batch_id": "' + batch["batch_id"] + '"', task)
        self.assertIn("reason", task)
        self.assertIn("sources", task)
        self.assertNotIn("next_page_argv", task)
        all_rows = []
        for name in package["evidence_files"]:
            text = Path(name).read_text()
            self.assertNotIn("next_page_argv", text)
            self.assertNotIn("--format agent", text)
            all_rows.extend(json.loads(text.split("\n\ncontacts:\n", 1)[1]))
        for page in package["evidence_pages"]:
            self.assertEqual(page["characters"], len(Path(page["file"]).read_text()))
        self.assertEqual({row["linkedin_url"] for row in all_rows}, {row["linkedin_url"] for row in records})
        path = Path(package["decisions_file"])
        payload = json.loads(path.read_text())
        self.assertEqual(len(payload["decisions"]), 9)
        before = self.registry.read_bytes()
        self.run_cli("review-batch", "--apply", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        payload["reviewer"] = "/root/independent"
        for row in payload["decisions"]:
            row.update(decision="approved", reason="Observed relevant engineering team", priority=2)
        path.write_text(json.dumps(payload))
        applied = json.loads(self.run_cli("review-batch", "--apply", str(path), "--summary").stdout)
        self.assertEqual(applied["applied_count"], 9)
        self.assertEqual(applied["remaining"], 0)
        self.run_cli("review-batch", "--batch-id", batch["batch_id"], "--export", str(folder), code=1)

    def test_contact_lifecycle_and_duplicate_protection(self):
        added = self.add_contact()
        self.assertEqual(added["linkedin_url"], URL)
        self.assertIsNone(added["sent_at"])
        before = self.registry.read_bytes()
        self.run_cli("add", "--url", URL, "--name", "Duplicate", "--role", "founder", "--resume", "pr", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(json.loads(self.run_cli("get", "--url", URL).stdout), added)
        updated = json.loads(self.run_cli("update", "--url", URL, "--role", "founder",
                                         "--resume", "pr", "--company", "Example Inc").stdout)
        self.assertEqual(updated["added_at"], added["added_at"])
        self.assertEqual(json.loads(self.run_cli("list", "--unsent", "--role", "founder", "--resume", "pr").stdout), [updated])
        self.assertEqual(json.loads(self.run_cli("list", "--role", "hr").stdout), [])
        self.run_cli("mark-sent", "--url", URL, "--at", "2026-11-30T17:00:00", code=1)
        sent = json.loads(self.run_cli("mark-sent", "--url", URL, "--at", "2026-11-30T18:00:00+01:00").stdout)
        self.assertEqual(sent["sent_at"], "2026-11-30T17:00:00Z")
        self.assertEqual(json.loads(self.run_cli("list", "--unsent").stdout), [])
        before = self.registry.read_bytes()
        self.run_cli("mark-sent", "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(len(json.loads(self.run_cli("list").stdout)), 1)

    def test_company_outreach_marks_peers_without_faking_personal_send(self):
        rows = self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        for row in batch["contacts"][:3]:
            self.decide(row, batch)
        first, second, third = rows[:3]
        draft = json.loads(self.run_cli("message", "--url", first["linkedin_url"]).stdout)
        self.assertEqual(draft["company_outreach_marked"], [])
        self.assertFalse(any("company_outreach" in r for r in json.loads(self.registry.read_text())))
        result = json.loads(self.run_cli("message", "--url", first["linkedin_url"], "--mark-sent").stdout)
        self.assertEqual(len(result["company_outreach_marked"]), 9)
        peer = json.loads(self.run_cli("get", "--url", second["linkedin_url"]).stdout)
        self.assertIsNone(peer["sent_at"])
        self.assertEqual(peer["previous_message"], "not_found")
        self.assertEqual(peer["review_status"], "approved")
        self.assertEqual(peer["priority"], 3)
        self.assertEqual(peer["company_outreach"]["status"], "company_contacted")
        self.assertEqual(peer["company_outreach"]["contacts"][0]["linkedin_url"], first["linkedin_url"])
        self.assertEqual(peer["company_outreach"]["contacts"][0]["sent_source"], "message_request")
        self.assertEqual(json.loads(self.run_cli("top", "--limit", "10").stdout)["returned_count"], 0)
        self.assertEqual(json.loads(self.run_cli("list", "--sendable").stdout), [])
        self.assertEqual(len(json.loads(self.run_cli("list", "--company-contacted").stdout)), 9)
        # An explicit draft remains possible, with a warning and the other recipient.
        draft = json.loads(self.run_cli("message", "--url", second["linkedin_url"]).stdout)
        self.assertTrue(draft["warnings"])
        sent = json.loads(self.run_cli("mark-sent", "--url", second["linkedin_url"]).stdout)
        self.assertEqual(len(sent["company_outreach_marked"]), 8)
        peer = json.loads(self.run_cli("get", "--url", third["linkedin_url"]).stdout)
        self.assertEqual(len(peer["company_outreach"]["contacts"]), 2)
        self.run_cli("update", "--url", third["linkedin_url"], "--company", "Other Inc")
        peer = json.loads(self.run_cli("get", "--url", third["linkedin_url"]).stdout)
        self.assertNotIn("company_outreach", peer)
        before = self.registry.read_bytes()
        self.run_cli("mark-sent", "--url", first["linkedin_url"], code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("company-outreach")
        after = self.registry.read_bytes()
        self.run_cli("company-outreach")
        self.assertEqual(self.registry.read_bytes(), after)

    def test_all_twelve_templates_and_stored_contact(self):
        self.populate(20)
        batch = json.loads(self.run_cli("review-batch").stdout)
        texts = set()
        for index, (role, resume) in enumerate(itertools.product(("hr", "developer", "founder"), ("bn", "fr", "pr", "ai"))):
            if index == 10:
                batch = json.loads(self.run_cli("review-batch").stdout)
            with self.subTest(role=role, resume=resume):
                contact = batch["contacts"][index % 10]
                self.decide(contact, batch, "approved", "--role", role, "--resume", resume)
                result = json.loads(self.run_cli("message", "--url", contact["linkedin_url"]).stdout)
                self.assertTrue(result["body"].startswith("Hi Alex,"))
                self.assertIn(" at Example Inc", result["body"])
                self.assertNotIn("{", result["body"])
                self.assertIsNone(result["subject"])
                self.assertFalse(result["sending_authorised"])
                self.assertTrue(Path(result["resume_path"]).is_file())
                self.assertEqual(result["resume_link"], "[CV %s (PDF)](<%s>)" % (resume, result["resume_path"]))
                self.assertEqual((result["role"], result["resume"]), (role, resume))
                before_short = self.registry.read_bytes()
                short = json.loads(self.run_cli("message", "--url", contact["linkedin_url"], "--short").stdout)
                self.assertEqual(short["variant"], "short")
                self.assertEqual(short["character_limit"], 300)
                self.assertEqual(short["character_count"], len(short["body"]))
                self.assertLessEqual(len(short["body"]), 300)
                self.assertNotEqual(short["body"], result["body"])
                self.assertNotIn("attached", short["body"])
                self.assertIsNone(short["resume_link"])
                self.assertIsNone(short["resume_path"])
                self.assertIsNone(short["subject"])
                self.assertEqual(self.registry.read_bytes(), before_short)
                texts.add(result["body"])
        self.assertEqual(len(texts), 12)
        before = self.registry.read_bytes()
        url = batch["contacts"][0]["linkedin_url"]
        text = self.run_cli("message", "--url", url, "--text").stdout
        self.assertTrue(text.startswith("Hi Alex,"))
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("message", "--url", url, "--role", "hr", code=2)
        self.run_cli("message", "--role", "hr", "--resume", "bn", code=2)

    def test_review_threshold_resume_and_message_gates(self):
        records = self.populate(9)
        url = records[0]["linkedin_url"]
        for command in (("review-batch",), ("message", "--url", url)):
            error = json.loads(self.run_cli(*command, code=1).stderr)
            self.assertEqual(error["code"], "insufficient_contacts")
            self.assertEqual(error["data"]["needed"], 1)
        self.run_cli("review", "--url", url, "--batch-id", "fake", "--decision", "approved",
                     "--reviewer", "subagent", "--reason", "Reason", code=1)
        self.run_cli("add", "--url", "linkedin.com/in/tenth", "--name", "Tenth", "--role", "founder", "--resume", "pr")
        self.assertEqual(json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"], "review_required")
        batch = json.loads(self.run_cli("review-batch").stdout)
        self.assertEqual(len(batch["contacts"]), 10)
        self.assertEqual(json.loads(self.run_cli("review-batch").stdout), batch)
        reviewed = self.decide(batch["contacts"][0], batch, "approved", "--role", "developer", "--resume", "fr")
        self.assertEqual(reviewed["review_status"], "approved")
        self.assertEqual(reviewed["review"]["reviewer"], "/root/contact-review")
        self.run_cli("message", "--url", url)
        self.assertEqual(json.loads(self.run_cli("review-batch").stdout)["remaining"], 9)
        # An issued batch can be finished even when fewer than 10 remain pending.
        self.assertEqual(json.loads(self.run_cli("message", "--url", batch["contacts"][1]["linkedin_url"], code=1).stderr)["code"], "review_required")
        skipped = self.decide(batch["contacts"][1], batch, "skipped")
        self.assertEqual(json.loads(self.run_cli("message", "--url", skipped["linkedin_url"], code=1).stderr)["code"], "contact_skipped")
        self.assertEqual(len(json.loads(self.run_cli("list", "--review-status", "approved").stdout)), 1)
        self.run_cli("update", "--url", url, "--status", "contact_required")
        self.assertTrue(json.loads(self.run_cli("message", "--url", url).stdout)["draft_only"])
        self.run_cli("update", "--url", url, "--status", "ready")
        self.run_cli("message", "--url", url)
        self.run_cli("mark-sent", "--url", url)
        self.assertEqual(json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"], "already_sent")

    def test_review_invalidation_and_new_batches(self):
        self.populate(20)
        batch = json.loads(self.run_cli("review-batch").stdout)
        outsider = "https://www.linkedin.com/in/person-10/"
        self.run_cli("review", "--url", outsider, "--batch-id", batch["batch_id"], "--decision", "approved",
                     "--reviewer", "subagent", "--reason", "Reason", code=1)
        for contact in batch["contacts"]:
            self.decide(contact, batch)
        next_batch = json.loads(self.run_cli("review-batch").stdout)
        self.assertNotEqual(next_batch["batch_id"], batch["batch_id"])
        self.assertEqual(next_batch["remaining"], 10)
        url = batch["contacts"][0]["linkedin_url"]
        # Supplying unchanged fields preserves approval.
        self.assertEqual(json.loads(self.run_cli("update", "--url", url, "--role", "hr").stdout)["review_status"], "approved")
        updated = json.loads(self.run_cli("update", "--url", url, "--resume", "pr").stdout)
        self.assertEqual(updated["review_status"], "pending")
        self.assertNotIn("review", updated)
        self.assertEqual(updated["review_batch_id"], batch["batch_id"])
        self.run_cli("message", "--url", url, code=1)

    def test_exact_batch_handoff_and_instructions(self):
        self.populate(20)
        batch = json.loads(self.run_cli("review-batch").stdout)
        exact = json.loads(self.run_cli("review-batch", "--batch-id", batch["batch_id"]).stdout)
        self.assertEqual(len(exact["contacts"]), 10)
        self.assertIn("--format agent", exact["handoff_command"])
        for contact in batch["contacts"]:
            self.decide(contact, batch)
        next_batch = json.loads(self.run_cli("review-batch").stdout)
        before = self.registry.read_bytes()
        completed = json.loads(self.run_cli("review-batch", "--batch-id", batch["batch_id"]).stdout)
        self.assertEqual(completed["remaining"], 0)
        self.assertEqual([r["linkedin_url"] for r in completed["contacts"]],
                         [r["linkedin_url"] for r in batch["contacts"]])
        self.assertNotEqual(completed["batch_id"], next_batch["batch_id"])
        instructions = self.run_cli("review-batch", "--batch-id", batch["batch_id"], "--format", "agent").stdout
        self.assertIn("независимый сабагент", instructions)
        self.assertIn("--reviewer YOUR_SUBAGENT_ID", instructions)
        self.assertIn("Не отправляй сообщения", instructions)
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("review-batch", "--batch-id", "unknown", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_bad_registry_is_never_overwritten(self):
        for contents in ("broken JSON", "{}", '[{"name": "Incomplete"}]'):
            with self.subTest(contents=contents):
                self.registry.write_text(contents, encoding="utf-8")
                result = self.run_cli("add", "--url", URL, "--name", "Alex", "--role", "hr", "--resume", "bn", code=1)
                self.assertIn("message", json.loads(result.stderr))
                self.assertEqual(self.registry.read_text(encoding="utf-8"), contents)
        self.registry.unlink()
        self.assertEqual(json.loads(self.run_cli("list").stdout), [])
        self.assertFalse(self.registry.exists())

    def test_contact_required_and_legacy_records(self):
        added = self.add_contact()
        self.assertEqual(added["status"], "ready")
        blocked = json.loads(self.run_cli("update", "--url", URL, "--status", "contact_required").stdout)
        self.assertIsNone(blocked["sent_at"])
        self.assertEqual(blocked["added_at"], added["added_at"])
        self.assertEqual(json.loads(self.run_cli("list", "--unsent", "--status", "ready").stdout), [])
        self.assertEqual(json.loads(self.run_cli("list", "--status", "contact_required").stdout), [blocked])
        self.assertEqual(json.loads(self.run_cli("list", "--unsent").stdout), [blocked])
        self.run_cli("update", "--url", URL, "--status", "ready")
        self.assertEqual(len(json.loads(self.run_cli("list", "--unsent", "--status", "ready").stdout)), 1)
        second = json.loads(self.run_cli("add", "--url", "linkedin.com/in/second", "--name", "Second",
                                        "--role", "hr", "--resume", "bn", "--status", "contact_required").stdout)
        self.assertEqual(second["status"], "contact_required")
        self.run_cli("update", "--url", URL, "--status", "invalid", code=2)
        del added["status"]
        self.registry.write_text(json.dumps([added]), encoding="utf-8")
        before = self.registry.read_bytes()
        self.assertEqual(json.loads(self.run_cli("get", "--url", URL).stdout)["status"], "ready")
        self.assertEqual(self.registry.read_bytes(), before)
        added["status"] = "invalid"
        self.registry.write_text(json.dumps([added]), encoding="utf-8")
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", URL, "--status", "ready", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_help_and_invalid_inputs(self):
        self.assertIn("Offline workflow", self.run_cli("help").stdout)
        self.assertIn("--text", self.run_cli("help", "message").stdout)
        self.assertIn("--registry", self.run_cli("--help").stdout)
        for url in ("https://example.com/in/alex", "https://www.linkedin.com/company/alex", "https://linkedin.com/in/a/b"):
            self.run_cli("get", "--url", url, code=1)
        self.run_cli("get", "--url", URL, code=1)
        self.run_cli("add", "--url", URL, "--name", " ", "--role", "hr", "--resume", "bn", code=1)
        self.run_cli("list", "--role", "unknown", code=2)
        self.add_contact()
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)


    def test_snapshot_import_refresh_and_review_invalidation(self):
        snapshot = {"source": "user_browser_dom", "captured_at": "2026-11-30T18:00:00Z",
                    "linkedin_url": URL, "name": "Example Person",
                    "evidence": {"top_card": "Example Person\nEngineer at Example", "about": "Node.js product engineer", "experience": None}}
        path = Path(self.directory.name) / "profile.json"
        # Real profile stdout can be passed straight back to save-profile.
        path.write_text(json.dumps({"ok": True, "data": snapshot}), encoding="utf-8")
        saved = json.loads(self.run_cli("save-profile", "--file", str(path), "--url", URL,
                                       "--role", "developer", "--resume", "bn", "--company", "Example").stdout)
        self.assertTrue(saved["created"])
        self.assertEqual(saved["contact"]["profile_snapshot"]["name"], "Example Person")
        self.assertEqual(saved["contact"]["channel"], "unknown")
        self.populate(9)
        batch = json.loads(self.run_cli("review-batch").stdout)
        self.decide(saved["contact"], batch)
        self.run_cli("update", "--url", URL, "--channel", "free_inmail", "--previous-message", "not_found")
        snapshot["captured_at"] = "2026-11-30T19:00:00Z"
        snapshot["warnings"] = ["Different warning"]
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        refreshed = json.loads(self.run_cli("save-profile", "--file", str(path), "--url", URL).stdout)
        self.assertFalse(refreshed["created"])
        self.assertFalse(refreshed["review_invalidated"])
        self.assertEqual(refreshed["contact"]["review_status"], "approved")
        self.assertEqual(refreshed["contact"]["profile_checked_at"], snapshot["captured_at"])
        self.assertEqual(refreshed["contact"]["channel"], "free_inmail")
        changed = json.loads(self.run_cli("save-profile", "--file", str(path), "--url", URL, "--company", "New Company").stdout)
        self.assertTrue(changed["review_invalidated"])
        self.assertEqual(changed["contact"]["review_status"], "pending")
        self.assertEqual(changed["contact"]["review_batch_id"], batch["batch_id"])
        self.decide(changed["contact"], batch)
        snapshot["evidence"]["about"] = "Now operating a different business"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        changed = json.loads(self.run_cli("save-profile", "--file", str(path), "--url", URL).stdout)
        self.assertTrue(changed["review_invalidated"])
        before = self.registry.read_bytes()
        self.run_cli("save-profile", "--file", str(path), "--url", "linkedin.com/in/other", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        path.write_text('{"ok":false,"data":{}}', encoding="utf-8")
        self.run_cli("save-profile", "--file", str(path), "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_drafts_need_no_channel_history_or_paid_confirmation(self):
        self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        contact = batch["contacts"][0]
        url = contact["linkedin_url"]
        self.decide(contact, batch)
        self.run_cli("update", "--url", url, "--previous-message", "unknown")
        before = self.registry.read_bytes()
        self.assertTrue(json.loads(self.run_cli("message", "--url", url).stdout)["draft_only"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("update", "--url", url, "--previous-message", "found")
        self.assertEqual(json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"], "previous_message_found")
        self.assertIsNone(json.loads(self.run_cli("get", "--url", url).stdout)["sent_at"])
        self.run_cli("update", "--url", url, "--previous-message", "not_found", "--channel", "unknown")
        self.assertTrue(json.loads(self.run_cli("message", "--url", url).stdout)["body"])
        self.run_cli("update", "--url", url, "--channel", "paid_inmail")
        self.assertTrue(json.loads(self.run_cli("message", "--url", url).stdout)["draft_only"])
        draft = json.loads(self.run_cli("message", "--url", url, "--allow-paid").stdout)
        self.assertTrue(draft["subject"])
        self.assertFalse(draft["sending_authorised"])
        self.assertEqual(json.loads(self.run_cli("list", "--sendable").stdout), [])
        self.run_cli("update", "--url", url, "--channel", "free_inmail", "--checked-at", "2026-11-30T18:30:00Z")
        self.assertEqual(len(json.loads(self.run_cli("list", "--sendable").stdout)), 1)
        self.assertTrue(json.loads(self.run_cli("message", "--url", url).stdout)["subject"])
        self.run_cli("update", "--url", url, "--channel", "direct")
        self.assertIsNone(json.loads(self.run_cli("message", "--url", url).stdout)["subject"])
        current = json.loads(self.run_cli("get", "--url", url).stdout)
        self.assertEqual(current["review_status"], "approved")
        self.assertEqual(current["check_source"], "user_browser")

    def test_message_request_records_once_without_claiming_browser_history(self):
        self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        contact = batch["contacts"][0]
        url = contact["linkedin_url"]
        self.decide(contact, batch)
        self.run_cli("update", "--url", url, "--channel", "unknown", "--previous-message", "unknown")
        before = json.loads(self.registry.read_text())
        draft = json.loads(self.run_cli("message", "--url", url, "--mark-sent").stdout)
        self.assertTrue(draft["body"])
        self.assertTrue(draft["resume_link"])
        self.assertTrue(draft["send_recorded"])
        self.assertEqual(draft["sent_source"], "message_request")
        self.assertEqual(draft["sent_at_basis"], "request_recorded_at")
        rows = json.loads(self.registry.read_text())
        row = next(r for r in rows if r["linkedin_url"] == url)
        self.assertEqual(row["sent_at"], draft["sent_at"])
        self.assertEqual(row["previous_message"], "unknown")
        self.assertEqual(row["channel"], "unknown")
        self.assertEqual([{k: v for k, v in r.items() if k != "company_outreach"} for r in rows if r["linkedin_url"] != url], [r for r in before if r["linkedin_url"] != url])
        saved = self.registry.read_bytes()
        self.assertEqual(json.loads(self.run_cli("message", "--url", url, "--mark-sent", code=1).stderr)["code"], "already_sent")
        self.assertEqual(self.registry.read_bytes(), saved)

    def test_message_generation_failure_does_not_record_send(self):
        self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        contact = batch["contacts"][0]
        self.decide(contact, batch)
        parser, _ = contacts.build_parser()
        args = parser.parse_args(["--registry", str(self.registry), "message", "--url", contact["linkedin_url"], "--mark-sent"])
        before = self.registry.read_bytes()
        with patch.dict(contacts.RESUMES, {contact["resume"]: Path(self.directory.name)/"missing.pdf"}), patch.object(contacts, "save_registry") as save:
            with self.assertRaises(ValueError):
                contacts.execute(args)
            save.assert_not_called()
        self.assertEqual(self.registry.read_bytes(), before)

    def test_snapshot_stdin_import(self):
        snapshot = {"source": "user_browser_dom", "linkedin_url": URL, "captured_at": "2026-11-30T18:00:00Z",
                    "name": "Example", "evidence": {"top_card": "Example\nFounder"}}
        result = subprocess.run([sys.executable, str(SCRIPT), "--registry", str(self.registry), "save-profile",
                                 "--file", "-", "--url", URL, "--role", "founder", "--resume", "pr"],
                                input=json.dumps(snapshot), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        envelope = json.loads(result.stdout)
        self.assertEqual(envelope["code"], "profile_saved")
        self.assertEqual(envelope["next_action"]["type"], "user")

    def test_bulk_review_is_atomic_and_returns_final_counts(self):
        self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        payload = {"batch_id": batch["batch_id"], "reviewer": "/root/bulk-review",
                   "decisions": [{"url": record["linkedin_url"], "decision": "skipped" if index == 3 else "approved",
                                  "reason": "Independent profile evidence", "role": "hr", "resume": "fr", "priority": 2}
                                 for index, record in enumerate(batch["contacts"])]}
        path = Path(self.directory.name) / "decisions.json"
        before = self.registry.read_bytes()
        payload["decisions"][-1]["resume"] = "invalid"
        path.write_text(json.dumps(payload))
        self.run_cli("review-batch", "--apply", str(path), "--summary", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        payload["decisions"][-1]["resume"] = "fr"
        path.write_text(json.dumps(payload))
        result = json.loads(self.run_cli("review-batch", "--apply", str(path), "--summary").stdout)
        self.assertEqual(result["applied_count"], 10)
        self.assertEqual(result["remaining"], 0)
        self.assertEqual(result["counts"], {"approved": 9, "skipped": 1, "pending": 0})
        self.assertTrue(result["is_summary"])
        first = json.loads(self.run_cli("get", "--url", batch["contacts"][0]["linkedin_url"]).stdout)
        self.assertEqual(first["resume"], "fr")
        self.assertEqual(first["review"]["reviewer"], "/root/bulk-review")
        before = self.registry.read_bytes()
        self.run_cli("review-batch", "--apply", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_bulk_rejects_duplicate_and_foreign_urls_without_writes(self):
        records = self.populate(20)
        batch = json.loads(self.run_cli("review-batch").stdout)
        first = {"url": records[0]["linkedin_url"], "decision": "approved", "reason": "Reason", "role": "hr", "resume": "fr", "priority": 2}
        foreign = dict(first, url=records[-1]["linkedin_url"])
        path = Path(self.directory.name) / "bad-decisions.json"
        before = self.registry.read_bytes()
        for decisions in ([first, first], [first, foreign], []):
            path.write_text(json.dumps({"batch_id": batch["batch_id"], "reviewer": "reviewer", "decisions": decisions}))
            self.run_cli("review-batch", "--apply", str(path), code=1)
            self.assertEqual(self.registry.read_bytes(), before)

    def test_collect_combines_capture_save_and_observations(self):
        snapshot = {"source": "user_browser_dom", "linkedin_url": URL, "name": "Example",
                    "captured_at": "2026-11-30T18:00:00Z", "evidence": {"top_card": "Example\nFounder"}}
        parser, _ = contacts.build_parser()
        args = parser.parse_args(["--registry", str(self.registry), "collect", "--html", "saved.html", "--url", URL,
                                  "--role", "founder", "--resume", "pr", "--channel", "free_inmail",
                                  "--previous-message", "not_found", "--summary"])
        with patch.object(contacts, "local_html_profile", return_value=snapshot) as capture:
            result = contacts.execute(args)
        capture.assert_called_once_with(Path("saved.html"), URL)
        self.assertTrue(result["created"])
        self.assertEqual(result["contact"]["channel"], "free_inmail")
        self.assertEqual(result["contact"]["previous_message"], "not_found")
        compact = contacts.output_data(args, result)
        self.assertNotIn("profile_snapshot", compact["contact"])
        self.assertEqual(compact["observed_profile"]["excerpts"]["top_card"], "Example\nFounder")
        self.assertEqual(compact["observed_profile"]["captured_at"], snapshot["captured_at"])
        self.assertEqual(compact["review_queue"]["needed_for_new_batch"], 9)
        self.assertIn("profile_snapshot", json.loads(self.registry.read_text())[0])
        before = self.registry.read_bytes()
        with patch.object(contacts, "local_html_profile", side_effect=contacts.WorkflowError("profile_mismatch", "Wrong profile")):
            with self.assertRaises(contacts.WorkflowError):
                contacts.execute(args)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_profile_summary_preserves_full_file_and_cannot_be_imported(self):
        snapshot = {"source": "user_browser_dom", "linkedin_url": URL, "name": "Example",
                    "captured_at": "2026-11-30T18:00:00Z",
                    "evidence": {"top_card": "Example", "about": "Long evidence " * 500, "experience": "Engineer"}}
        path = Path(self.directory.name) / "full-profile.json"
        parser, _ = contacts.build_parser()
        args = parser.parse_args(["--registry", str(self.registry), "profile", "--html", "saved.html", "--url", URL,
                                  "--output", str(path), "--summary"])
        with patch.object(contacts, "local_html_profile", return_value=snapshot):
            result = contacts.execute(args)
        self.assertEqual(json.loads(path.read_text()), snapshot)
        compact = contacts.output_data(args, result)
        self.assertTrue(compact["excerpt_truncated"]["about"])
        self.assertEqual(compact["snapshot_file"], str(path.resolve()))
        action = contacts.next_action(args, result)
        self.assertEqual(action["snapshot_file"], str(path.resolve()))
        self.assertIn(str(path.resolve()), action["save_argv"])
        with self.assertRaises(ValueError):
            contacts.validate_snapshot(compact, URL)
        saved = json.loads(self.run_cli("save-profile", "--url", URL, "--file", str(path),
                                       "--role", "developer", "--resume", "bn").stdout)
        self.assertEqual(saved["contact"]["profile_snapshot"]["evidence"]["about"], snapshot["evidence"]["about"])
        before = self.registry.read_bytes()
        for invalid_output in (self.registry, None):
            args.output = invalid_output
            with patch.object(contacts, "local_html_profile") as capture:
                with self.assertRaises(ValueError):
                    contacts.execute(args)
                capture.assert_not_called()
        self.assertEqual(self.registry.read_bytes(), before)

    def test_add_preserves_untouched_legacy_objects(self):
        legacy = self.add_contact()
        for key in ("channel", "previous_message", "status"):
            legacy.pop(key)
        self.registry.write_text(json.dumps([legacy]))
        self.run_cli("add", "--url", "linkedin.com/in/new-person", "--name", "New",
                     "--role", "hr", "--resume", "fr")
        stored = json.loads(self.registry.read_text())
        self.assertEqual(stored[0], legacy)
        view = json.loads(self.run_cli("get", "--url", URL).stdout)
        self.assertEqual(view["channel"], "unknown")
        self.assertEqual(view["previous_message"], "unknown")
        self.assertEqual(json.loads(self.run_cli("list", "--format", "urls").stdout),
                         [URL, "https://www.linkedin.com/in/new-person/"])

    def test_company_enrichment_preserves_review_for_same_employer(self):
        self.populate()
        batch = json.loads(self.run_cli("review-batch").stdout)
        record = batch["contacts"][0]
        self.decide(record, batch)
        stored = json.loads(self.registry.read_text())
        stored[0]["company"] = "Example Inc"  # Existing legacy data remains readable.
        self.registry.write_text(json.dumps(stored))
        company = {"name": "Example Inc", "website": "https://example.com/", "relationship": "employer",
                   "job_title": "Engineer", "checked_at": "2026-11-30T18:00:00Z",
                   "sources": [record["linkedin_url"], "https://example.com/about"]}
        client = {"name": "Client", "website": None, "relationship": "client",
                  "checked_at": "2026-11-30T18:00:00Z", "sources": [record["linkedin_url"]]}
        payload = {"contacts": [{"url": record["linkedin_url"], "company": company, "other_companies": [client]}]}
        path = Path(self.directory.name) / "companies.json"
        path.write_text(json.dumps(payload))
        result = json.loads(self.run_cli("company-enrich", "--file", str(path), "--summary").stdout)
        self.assertEqual(result["updated_count"], 1)
        self.assertEqual(result["review_invalidated_count"], 0)
        self.assertEqual(result["website_known_count"], 1)
        view = json.loads(self.run_cli("get", "--url", record["linkedin_url"]).stdout)
        self.assertEqual(view["review_status"], "approved")
        self.assertEqual(view["company"], company)
        self.assertEqual(view["other_companies"], [client])
        self.assertEqual(json.loads(self.registry.read_text())[1:], stored[1:])
        self.run_cli("update", "--url", record["linkedin_url"], "--company", "Example Inc")
        view = json.loads(self.run_cli("get", "--url", record["linkedin_url"]).stdout)
        self.assertEqual(view["company"]["website"], "https://example.com/")
        self.assertEqual(view["review_status"], "approved")
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", record["linkedin_url"], "--company", "Client", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertIn(" at Example Inc", json.loads(self.run_cli("message", "--url", record["linkedin_url"]).stdout)["body"])
        payload["contacts"][0]["company"]["name"] = "New Employer"
        path.write_text(json.dumps(payload))
        result = json.loads(self.run_cli("company-enrich", "--file", str(path), "--summary").stdout)
        self.assertEqual(result["review_invalidated_count"], 1)
        self.assertEqual(result["pending_urls"], [record["linkedin_url"]])

    def test_company_batch_validation_is_atomic(self):
        records = self.populate(2)
        valid = {"name": "Example Inc", "website": "https://example.com/", "checked_at": "2026-11-30T18:00:00Z", "sources": [records[0]["linkedin_url"]]}
        path = Path(self.directory.name) / "companies.json"
        before = self.registry.read_bytes()
        for invalid in (dict(valid, website="javascript:alert(1)"), dict(valid, sources=[]),
                        dict(valid, linkedin_url=records[1]["linkedin_url"]), dict(valid, invented_field="value")):
            path.write_text(json.dumps({"contacts": [{"url": records[0]["linkedin_url"], "company": valid},
                                                      {"url": records[1]["linkedin_url"], "company": invalid}]}))
            self.run_cli("company-enrich", "--file", str(path), code=1)
            self.assertEqual(self.registry.read_bytes(), before)
        path.write_text(json.dumps({"contacts": [{"url": records[0]["linkedin_url"], "company": valid,
                                                  "other_companies": [valid]}]}))
        self.run_cli("company-enrich", "--file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_company_file_input_keeps_enriched_object(self):
        company = {"name": "School", "website": None, "linkedin_url": "https://linkedin.com/school/example/?trk=test",
                   "checked_at": "2026-11-30T18:00:00Z", "sources": ["https://example.edu/"]}
        path = Path(self.directory.name) / "company.json"
        path.write_text(json.dumps(company))
        added = json.loads(self.run_cli("add", "--url", URL, "--name", "Example", "--role", "developer", "--resume", "fr",
                                       "--company-file", str(path)).stdout)
        self.assertEqual(added["company"]["linkedin_url"], "https://www.linkedin.com/school/example/")
        self.assertIsNone(added["company"]["website"])
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", URL, "--company", "Conflicting", "--company-file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)






    def test_review_pages_preserve_all_evidence_and_never_mutate_registry(self):
        records = self.populate()
        parser, _ = contacts.build_parser()
        # Feed deliberately large full evidence without writing synthetic production data.
        for index, row in enumerate(records):
            row["profile_snapshot"] = {"source": "user_browser_dom", "linkedin_url": row["linkedin_url"],
                "evidence": {"about": ("Evidence %s " % index) * (3000 if index == 2 else 600)},
                "preparation": {"steps": ["collection mechanics"]}, "warnings": ["Experience missing"],
                "completeness": {"experience": "missing"}}
        args = parser.parse_args(["review-batch", "--batch-id", "test-batch", "--format", "agent", "--page", "1"])
        seen, page, last_info = {}, 1, None
        before = self.registry.read_bytes()
        while True:
            args.page = page
            result = contacts.batch_output(args, "test-batch", records)
            info = json.loads(result.split("page_info:\n", 1)[1].split("\n\ncontacts:\n", 1)[0])
            rows = json.loads(result.split("\n\ncontacts:\n", 1)[1])
            for row in rows:
                self.assertNotIn(row["linkedin_url"], seen)
                self.assertNotIn("preparation", row["profile_snapshot"])
                self.assertEqual(row["profile_snapshot"]["warnings"], ["Experience missing"])
                seen[row["linkedin_url"]] = row["profile_snapshot"]["evidence"]
            if not info["next_page_argv"]:
                last_info = info
                break
            next_args = parser.parse_args(info["next_page_argv"][2:])
            self.assertEqual(next_args.batch_id, "test-batch")
            page = next_args.page
        self.assertGreater(page, 1)
        self.assertEqual(len(seen), 10)
        self.assertEqual(seen, {row["linkedin_url"]: row["profile_snapshot"]["evidence"] for row in records})
        args.page = last_info["page_count"] + 1
        with self.assertRaises(ValueError):
            contacts.batch_output(args, "test-batch", records)
        self.run_cli("review-batch", "--page", "1", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_next_action_counts_only_unassigned_and_is_executable(self):
        records = self.populate(17)
        old_batch = json.loads(self.run_cli("review-batch").stdout)
        for record in records[:7]:
            self.decide(record, old_batch)
        old_stored = json.loads(self.registry.read_text())[:10]
        parser, _ = contacts.build_parser()
        args = parser.parse_args(["--registry", str(self.registry), "get", "--url", records[-1]["linkedin_url"]])
        result = contacts.execute(args)
        action = contacts.next_action(args, result)
        self.assertEqual(action["type"], "user")
        self.assertEqual(action["review_queue"]["assigned_pending_count"], 3)
        self.assertEqual(action["review_queue"]["needed_for_new_batch"], 3)
        failure = json.loads(self.run_cli("message", "--url", records[-1]["linkedin_url"], code=1).stderr)
        self.assertEqual(failure["code"], "insufficient_contacts")
        for index in range(3):
            self.run_cli("add", "--url", "linkedin.com/in/new-%s" % index,
                         "--name", "New", "--role", "developer", "--resume", "bn")
        result = contacts.execute(args)
        action = contacts.next_action(args, result)
        selected = json.loads(action["stdin"])
        self.assertEqual(len(selected), 10)
        self.assertTrue(set(selected).isdisjoint(record["linkedin_url"] for record in records[:10]))
        applied = subprocess.run(action["argv"], input=action["stdin"], text=True, capture_output=True)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(json.loads(applied.stdout)["data"]["remaining"], 10)
        self.assertEqual(json.loads(self.registry.read_text())[:10], old_stored)

    def test_select_new_ten_without_touching_pending_older_batch(self):
        records = self.populate(20)
        old_batch = json.loads(self.run_cli("review-batch").stdout)
        old_stored = json.loads(self.registry.read_text())[:10]
        path = Path(self.directory.name) / "new-urls.json"
        path.write_text(json.dumps([record["linkedin_url"] for record in records[10:]]))
        new_batch = json.loads(self.run_cli("review-batch", "--urls-file", str(path), "--summary").stdout)
        self.assertNotEqual(new_batch["batch_id"], old_batch["batch_id"])
        self.assertEqual(new_batch["remaining"], 10)
        self.assertEqual(json.loads(self.registry.read_text())[:10], old_stored)
        before = self.registry.read_bytes()
        self.run_cli("review-batch", "--urls-file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        path.write_text(json.dumps([record["linkedin_url"] for record in records[10:19]] * 2))
        self.run_cli("review-batch", "--urls-file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
