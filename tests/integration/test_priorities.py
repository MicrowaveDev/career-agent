"""Subagent priority storage, atomic validation and read-only next-wave selection."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from career_agent import contacts, priorities


class Priorities(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = self.root / "contacts.json"
        self.parser, _ = contacts.build_parser()

    def row(self, name, priority=None, rank=1, **extra):
        row = {
            "name": name,
            "linkedin_url": "https://www.linkedin.com/in/" + name.lower() + "/",
            "role": "hr",
            "resume": "fr",
            "added_at": contacts.now(),
            "sent_at": None,
            "review_status": "approved",
            "review_batch_id": "review-batch",
            "review": {
                "reviewer": "independent",
                "reason": "Technical recruiting",
                "at": contacts.now(),
            },
            "channel": "unknown",
            "previous_message": "unknown",
            "status": "ready",
            "company": {"name": name + " Company"},
        }
        row.update(extra)
        if priority:
            row["priority"] = priority
            row["priority_review"] = {
                "reviewer": "ranking-agent",
                "reason": "Relevant technical hiring",
                "at": contacts.now(),
                "rank": rank,
                "evidence_hash": priorities.evidence_hash(row),
            }
        return row

    def run_command(self, *flags):
        return contacts.execute(self.parser.parse_args(["--registry", str(self.registry), *flags]))

    def payload(self, rows):
        return {
            "reviewer": "ranking-agent",
            "priorities": [
                {
                    "url": r["linkedin_url"],
                    "priority": 1,
                    "reason": "Technical hiring; source " + r["linkedin_url"],
                    "evidence_hash": priorities.evidence_hash(r),
                }
                for r in rows
            ],
        }

    def test_top_filters_sent_pending_skipped_found_and_preserves_every_byte(self):
        rows = [
            self.row("Alice", 1, 2),
            self.row("Bob", 1, 1),
            self.row("Carol", 2),
            self.row("Sent", 1, sent_at=contacts.now()),
            self.row("Pending", review_status="pending"),
            self.row("Skipped", review_status="skipped"),
            self.row(
                "Found",
                1,
                previous_message="found",
                checked_at=contacts.now(),
                check_source="user_browser",
            ),
        ]
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        result = self.run_command("top", "--limit", "2")
        self.assertEqual([r["name"] for r in result["contacts"]], ["Bob", "Alice"])
        self.assertEqual(result["eligible_count"], 3)
        self.assertEqual(result["contacts"][0]["priority"], 1)
        self.assertIn("--mark-sent", result["contacts"][0]["message_argv"])
        self.assertEqual(self.registry.read_bytes(), before)

    def test_top_excludes_contacted_companies_and_deduplicates_before_limit(self):
        rows = [
            self.row("AlreadySent", 1, sent_at=contacts.now(), company={"name": "Used"}),
            self.row("HiddenPeer", 1, company={"name": " used "}),
            self.row("First", 1, 1, company={"name": "Fresh"}),
            self.row("Second", 1, 2, company={"name": "fresh"}),
            self.row("Other", 2, company={"name": "Other"}),
            self.row("UnknownA", 3),
            self.row("UnknownB", 3),
        ]
        for row in rows[-2:]:
            row.pop("company", None)
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        result = self.run_command("top", "--limit", "4")
        self.assertEqual(
            [r["name"] for r in result["contacts"]], ["First", "Other", "UnknownA", "UnknownB"]
        )
        self.assertEqual(result["returned_count"], 4)
        self.assertEqual(result["filtering"]["company_contacted_excluded"], 1)
        self.assertEqual(result["filtering"]["same_company_candidates_excluded"], 1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_list_defaults_hide_company_peers_but_find_and_explicit_views_include_them(self):
        rows = [
            self.row("Sent", 1, sent_at=contacts.now(), company={"name": "Used"}),
            self.row("HiddenPeer", 1, company={"name": "Used"}),
            self.row("Fresh", 2),
        ]
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        self.assertEqual([r["name"] for r in self.run_command("list", "--unsent")], ["Fresh"])
        self.assertEqual(
            [
                r["name"]
                for r in self.run_command("list", "--unsent", "--include-contacted-companies")
            ],
            ["HiddenPeer", "Fresh"],
        )
        self.assertEqual(
            [r["name"] for r in self.run_command("list", "--company-contacted")], ["HiddenPeer"]
        )
        self.assertEqual(self.run_command("find", "HiddenPeer")["counts"]["found"], 1)
        self.assertEqual(self.run_command("get", rows[1]["linkedin_url"])["name"], "HiddenPeer")
        args = self.parser.parse_args(
            ["--registry", str(self.registry), "list", "--unsent", "--role", "hr"]
        )
        # An empty filtered list must not resurrect hidden colleagues in next_action.
        action = contacts.next_action(args, [])
        self.assertNotEqual(action.get("argv", [])[-1:], [rows[1]["linkedin_url"]])
        self.assertEqual(self.registry.read_bytes(), before)

    def test_unranked_contacts_require_review_instead_of_silent_heuristic(self):
        self.registry.write_text(json.dumps([self.row("Alice")]))
        before = self.registry.read_bytes()
        with self.assertRaises(contacts.WorkflowError) as error:
            self.run_command("top")
        self.assertEqual(error.exception.code, "priority_required")
        self.assertEqual(error.exception.details["unranked_count"], 1)
        self.assertIn("priority", error.exception.next_action["argv"])
        self.assertEqual(self.registry.read_bytes(), before)

    def test_apply_only_changes_priority_and_metadata_and_follows_agent_order(self):
        rows = [self.row("Alice"), self.row("Bob")]
        self.registry.write_text(json.dumps(rows))
        payload = self.payload(rows[::-1])
        path = self.root / "decisions.json"
        path.write_text(json.dumps(payload))
        result = self.run_command("priority", "--apply", str(path))
        self.assertEqual(result, {"applied_count": 2, "remaining_unranked": 0})
        after = json.loads(self.registry.read_text())
        for old, new in zip(rows, after):
            self.assertEqual(
                old, {k: v for k, v in new.items() if k not in ("priority", "priority_review")}
            )
        self.assertEqual([r["name"] for r in self.run_command("top")["contacts"]], ["Bob", "Alice"])

    def test_apply_is_atomic_for_invalid_duplicate_stale_or_ineligible_decisions(self):
        rows = [self.row("Alice"), self.row("Bob")]
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        payloads = []
        p = self.payload(rows)
        p["priorities"][1]["priority"] = True
        payloads.append(p)
        p = self.payload(rows)
        p["priorities"][1] = deepcopy(p["priorities"][0])
        payloads.append(p)
        p = self.payload(rows)
        p["priorities"][1]["evidence_hash"] = "stale"
        payloads.append(p)
        p = self.payload(rows)
        p["priorities"][1]["reason"] = None
        payloads.append(p)
        for p in payloads:
            path = self.root / "decisions.json"
            path.write_text(json.dumps(p))
            with self.assertRaises(ValueError):
                self.run_command("priority", "--apply", str(path))
            self.assertEqual(self.registry.read_bytes(), before)

    def test_export_is_local_complete_and_does_not_change_registry(self):
        rows = [self.row("Alice"), self.row("Sent", sent_at=contacts.now())]
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        result = self.run_command("priority", "--export", str(self.root / "package"))
        self.assertEqual(result["candidate_count"], 1)
        data = json.loads(Path(result["decisions_file"]).read_text())
        self.assertEqual(len(data["priorities"]), 1)
        self.assertIsNone(data["priorities"][0]["priority"])
        self.assertTrue(Path(result["task_file"]).is_file())
        self.assertEqual(self.registry.read_bytes(), before)

    def test_changed_profile_clears_priority_but_sent_filter_does_not(self):
        row = self.row("Alice", 1)
        contacts.invalidate_review(row)
        self.assertNotIn("priority", row)
        self.assertNotIn("priority_review", row)
        row = self.row("Bob", 1)
        contacts.record_send(row, source="message_request")
        self.assertEqual(row["priority"], 1)
        self.assertEqual(priorities.ranked_contacts([row]), [])

    def test_new_review_requires_explicit_fields_and_approved_goes_straight_to_top(self):
        row = self.row("Alice", review_status="pending")
        self.registry.write_text(json.dumps([row]))
        before = self.registry.read_bytes()
        base = [
            "review",
            "--url",
            row["linkedin_url"],
            "--batch-id",
            "review-batch",
            "--decision",
            "approved",
            "--reviewer",
            "independent",
            "--reason",
            "Relevant technical hiring, first wave; source profile",
        ]
        fields = ["--role", "hr", "--resume", "fr", "--priority", "1"]
        for missing in ("--role", "--resume", "--priority"):
            flags = list(fields)
            index = flags.index(missing)
            del flags[index : index + 2]
            with self.assertRaises(ValueError):
                self.run_command(*(base + flags))
            self.assertEqual(self.registry.read_bytes(), before)
        result = self.run_command(*(base + fields))
        self.assertEqual(result["priority"], 1)
        self.assertEqual(result["priority_review"]["reviewer"], "independent")
        self.assertEqual(result["review_status"], "approved")
        self.assertEqual(self.run_command("top")["contacts"][0]["name"], "Alice")

    def test_review_batch_missing_priority_rejects_all_decisions_before_write(self):
        rows = [
            self.row("Alice", review_status="pending"),
            self.row("Bob", review_status="pending"),
        ]
        self.registry.write_text(json.dumps(rows))
        before = self.registry.read_bytes()
        payload = {
            "batch_id": "review-batch",
            "reviewer": "independent",
            "decisions": [
                {
                    "url": r["linkedin_url"],
                    "decision": "approved",
                    "reason": "Technical recruiting; priority justified",
                    "role": "hr",
                    "resume": "fr",
                    "priority": 1,
                }
                for r in rows
            ],
        }
        payload["decisions"][1].pop("priority")
        path = self.root / "review-decisions.json"
        path.write_text(json.dumps(payload))
        with self.assertRaises(ValueError):
            self.run_command("review-batch", "--apply", str(path))
        self.assertEqual(self.registry.read_bytes(), before)
