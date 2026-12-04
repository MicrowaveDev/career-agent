import json
import subprocess
from pathlib import Path

from career_agent import contacts
from tests.helpers import RegistryTestCase


class TestReviews(RegistryTestCase):
    def test_export_review_package_has_all_evidence_and_executable_template(self):
        records = self.populate()
        batch = self.run_cli("review-batch").data
        self.decide(records[0], batch)
        folder = Path(self.directory.name) / "review-package"
        result = self.run_cli(
            "review-batch", "--batch-id", batch["batch_id"], "--export", str(folder), "--summary"
        ).data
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
        self.assertEqual(
            {row["linkedin_url"] for row in all_rows}, {row["linkedin_url"] for row in records}
        )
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
        applied = self.run_cli("review-batch", "--apply", str(path), "--summary").data
        self.assertEqual(applied["applied_count"], 9)
        self.assertEqual(applied["remaining"], 0)
        self.run_cli(
            "review-batch", "--batch-id", batch["batch_id"], "--export", str(folder), code=1
        )

    def test_review_threshold_resume_and_message_gates(self):
        records = self.populate(9)
        url = records[0]["linkedin_url"]
        for command in (("review-batch",), ("message", "--url", url)):
            error = json.loads(self.run_cli(*command, code=1).stderr)
            self.assertEqual(error["code"], "insufficient_contacts")
            self.assertEqual(error["data"]["needed"], 1)
        self.run_cli(
            "review",
            "--url",
            url,
            "--batch-id",
            "fake",
            "--decision",
            "approved",
            "--reviewer",
            "subagent",
            "--reason",
            "Reason",
            code=1,
        )
        self.run_cli(
            "add",
            "--url",
            "linkedin.com/in/tenth",
            "--name",
            "Tenth",
            "--role",
            "founder",
            "--resume",
            "pr",
        )
        self.assertEqual(
            json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"],
            "review_required",
        )
        batch = self.run_cli("review-batch").data
        self.assertEqual(len(batch["contacts"]), 10)
        self.assertEqual(self.run_cli("review-batch").data, batch)
        reviewed = self.decide(
            batch["contacts"][0], batch, "approved", "--role", "developer", "--resume", "fr"
        )
        self.assertEqual(reviewed["review_status"], "approved")
        self.assertEqual(reviewed["review"]["reviewer"], "/root/contact-review")
        self.run_cli("message", "--url", url)
        self.assertEqual(self.run_cli("review-batch").data["remaining"], 9)
        # An issued batch can be finished even when fewer than 10 remain pending.
        self.assertEqual(
            json.loads(
                self.run_cli(
                    "message", "--url", batch["contacts"][1]["linkedin_url"], code=1
                ).stderr
            )["code"],
            "review_required",
        )
        skipped = self.decide(batch["contacts"][1], batch, "skipped")
        self.assertEqual(
            json.loads(self.run_cli("message", "--url", skipped["linkedin_url"], code=1).stderr)[
                "code"
            ],
            "contact_skipped",
        )
        self.assertEqual(len(self.run_cli("list", "--review-status", "approved").data), 1)
        self.run_cli("update", "--url", url, "--status", "contact_required")
        self.assertTrue(self.run_cli("message", "--url", url).data["draft_only"])
        self.run_cli("update", "--url", url, "--status", "ready")
        self.run_cli("message", "--url", url)
        self.run_cli("mark-sent", "--url", url)
        self.assertEqual(
            json.loads(self.run_cli("message", "--url", url, code=1).stderr)["code"], "already_sent"
        )

    def test_review_invalidation_and_new_batches(self):
        self.populate(20)
        batch = self.run_cli("review-batch").data
        outsider = "https://www.linkedin.com/in/person-10/"
        self.run_cli(
            "review",
            "--url",
            outsider,
            "--batch-id",
            batch["batch_id"],
            "--decision",
            "approved",
            "--reviewer",
            "subagent",
            "--reason",
            "Reason",
            code=1,
        )
        for contact in batch["contacts"]:
            self.decide(contact, batch)
        next_batch = self.run_cli("review-batch").data
        self.assertNotEqual(next_batch["batch_id"], batch["batch_id"])
        self.assertEqual(next_batch["remaining"], 10)
        url = batch["contacts"][0]["linkedin_url"]
        # Supplying unchanged fields preserves approval.
        self.assertEqual(
            self.run_cli("update", "--url", url, "--role", "hr").data["review_status"], "approved"
        )
        updated = self.run_cli("update", "--url", url, "--resume", "pr").data
        self.assertEqual(updated["review_status"], "pending")
        self.assertNotIn("review", updated)
        self.assertEqual(updated["review_batch_id"], batch["batch_id"])
        self.run_cli("message", "--url", url, code=1)

    def test_exact_batch_handoff_and_instructions(self):
        self.populate(20)
        batch = self.run_cli("review-batch").data
        exact = self.run_cli("review-batch", "--batch-id", batch["batch_id"]).data
        self.assertEqual(len(exact["contacts"]), 10)
        self.assertIn("--format agent", exact["handoff_command"])
        for contact in batch["contacts"]:
            self.decide(contact, batch)
        next_batch = self.run_cli("review-batch").data
        before = self.registry.read_bytes()
        completed = self.run_cli("review-batch", "--batch-id", batch["batch_id"]).data
        self.assertEqual(completed["remaining"], 0)
        self.assertEqual(
            [r["linkedin_url"] for r in completed["contacts"]],
            [r["linkedin_url"] for r in batch["contacts"]],
        )
        self.assertNotEqual(completed["batch_id"], next_batch["batch_id"])
        instructions = self.run_cli(
            "review-batch", "--batch-id", batch["batch_id"], "--format", "agent"
        ).stdout
        self.assertIn("независимый сабагент", instructions)
        self.assertIn("--reviewer YOUR_SUBAGENT_ID", instructions)
        self.assertIn("Не отправляй сообщения", instructions)
        self.assertEqual(self.registry.read_bytes(), before)
        self.run_cli("review-batch", "--batch-id", "unknown", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_bulk_review_is_atomic_and_returns_final_counts(self):
        self.populate()
        batch = self.run_cli("review-batch").data
        payload = {
            "batch_id": batch["batch_id"],
            "reviewer": "/root/bulk-review",
            "decisions": [
                {
                    "url": record["linkedin_url"],
                    "decision": "skipped" if index == 3 else "approved",
                    "reason": "Independent profile evidence",
                    "role": "hr",
                    "resume": "fr",
                    "priority": 2,
                }
                for index, record in enumerate(batch["contacts"])
            ],
        }
        path = Path(self.directory.name) / "decisions.json"
        before = self.registry.read_bytes()
        payload["decisions"][-1]["resume"] = "invalid"
        path.write_text(json.dumps(payload))
        self.run_cli("review-batch", "--apply", str(path), "--summary", code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        payload["decisions"][-1]["resume"] = "fr"
        path.write_text(json.dumps(payload))
        result = self.run_cli("review-batch", "--apply", str(path), "--summary").data
        self.assertEqual(result["applied_count"], 10)
        self.assertEqual(result["remaining"], 0)
        self.assertEqual(result["counts"], {"approved": 9, "skipped": 1, "pending": 0})
        self.assertTrue(result["is_summary"])
        first = self.run_cli("get", "--url", batch["contacts"][0]["linkedin_url"]).data
        self.assertEqual(first["resume"], "fr")
        self.assertEqual(first["review"]["reviewer"], "/root/bulk-review")
        before = self.registry.read_bytes()
        self.run_cli("review-batch", "--apply", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_bulk_rejects_duplicate_and_foreign_urls_without_writes(self):
        records = self.populate(20)
        batch = self.run_cli("review-batch").data
        first = {
            "url": records[0]["linkedin_url"],
            "decision": "approved",
            "reason": "Reason",
            "role": "hr",
            "resume": "fr",
            "priority": 2,
        }
        foreign = dict(first, url=records[-1]["linkedin_url"])
        path = Path(self.directory.name) / "bad-decisions.json"
        before = self.registry.read_bytes()
        for decisions in ([first, first], [first, foreign], []):
            path.write_text(
                json.dumps(
                    {"batch_id": batch["batch_id"], "reviewer": "reviewer", "decisions": decisions}
                )
            )
            self.run_cli("review-batch", "--apply", str(path), code=1)
            self.assertEqual(self.registry.read_bytes(), before)

    def test_review_pages_preserve_all_evidence_and_never_mutate_registry(self):
        records = self.populate()
        parser, _ = contacts.build_parser()
        # Feed deliberately large full evidence without writing synthetic production data.
        for index, row in enumerate(records):
            row["profile_snapshot"] = {
                "source": "user_browser_dom",
                "linkedin_url": row["linkedin_url"],
                "evidence": {"about": ("Evidence %s " % index) * (3000 if index == 2 else 600)},
                "preparation": {"steps": ["collection mechanics"]},
                "warnings": ["Experience missing"],
                "completeness": {"experience": "missing"},
            }
        args = parser.parse_args(
            ["review-batch", "--batch-id", "test-batch", "--format", "agent", "--page", "1"]
        )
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
        self.assertEqual(
            seen, {row["linkedin_url"]: row["profile_snapshot"]["evidence"] for row in records}
        )
        args.page = last_info["page_count"] + 1
        with self.assertRaises(ValueError):
            contacts.batch_output(args, "test-batch", records)
        self.run_cli("review-batch", "--page", "1", code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_next_action_counts_only_unassigned_and_is_executable(self):
        records = self.populate(17)
        old_batch = self.run_cli("review-batch").data
        for record in records[:7]:
            self.decide(record, old_batch)
        old_stored = json.loads(self.registry.read_text())[:10]
        parser, _ = contacts.build_parser()
        args = parser.parse_args(
            ["--registry", str(self.registry), "get", "--url", records[-1]["linkedin_url"]]
        )
        result = contacts.execute(args)
        action = contacts.next_action(args, result)
        self.assertEqual(action["type"], "user")
        self.assertEqual(action["review_queue"]["assigned_pending_count"], 3)
        self.assertEqual(action["review_queue"]["needed_for_new_batch"], 3)
        failure = json.loads(
            self.run_cli("message", "--url", records[-1]["linkedin_url"], code=1).stderr
        )
        self.assertEqual(failure["code"], "insufficient_contacts")
        for index in range(3):
            self.run_cli(
                "add",
                "--url",
                "linkedin.com/in/new-%s" % index,
                "--name",
                "New",
                "--role",
                "developer",
                "--resume",
                "bn",
            )
        result = contacts.execute(args)
        action = contacts.next_action(args, result)
        selected = json.loads(action["stdin"])
        self.assertEqual(len(selected), 10)
        self.assertTrue(set(selected).isdisjoint(record["linkedin_url"] for record in records[:10]))
        applied = subprocess.run(
            action["argv"], input=action["stdin"], text=True, capture_output=True, timeout=30
        )
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(json.loads(applied.stdout)["data"]["remaining"], 10)
        self.assertEqual(json.loads(self.registry.read_text())[:10], old_stored)

    def test_select_new_ten_without_touching_pending_older_batch(self):
        records = self.populate(20)
        old_batch = self.run_cli("review-batch").data
        old_stored = json.loads(self.registry.read_text())[:10]
        path = Path(self.directory.name) / "new-urls.json"
        path.write_text(json.dumps([record["linkedin_url"] for record in records[10:]]))
        new_batch = self.run_cli("review-batch", "--urls-file", str(path), "--summary").data
        self.assertNotEqual(new_batch["batch_id"], old_batch["batch_id"])
        self.assertEqual(new_batch["remaining"], 10)
        self.assertEqual(json.loads(self.registry.read_text())[:10], old_stored)
        before = self.registry.read_bytes()
        self.run_cli("review-batch", "--urls-file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)
        path.write_text(json.dumps([record["linkedin_url"] for record in records[10:19]] * 2))
        self.run_cli("review-batch", "--urls-file", str(path), code=1)
        self.assertEqual(self.registry.read_bytes(), before)
