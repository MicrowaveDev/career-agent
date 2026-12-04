"""Command-line parsing, response envelopes and agent handoff actions."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from . import company_outreach, onboarding, settings
from . import contacts as engine


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def parse_args(self, args=None, namespace=None):
        (result, extras) = self.parse_known_args(args, namespace)
        self.help_topic = getattr(result, "command", None)
        registry = getattr(result, "registry", None)
        after = getattr(result, "registry_after", None)
        if registry is not None and after is not None and (registry.resolve() != after.resolve()):
            self.error("Conflicting --registry paths; supply one registry")
        result.registry = registry or after or engine.BASE / "contacts.json"
        self.error_registry = result.registry
        if extras:
            self.error("unrecognized arguments: " + " ".join(extras))
        alias = getattr(result, "input_alias", None)
        target = getattr(result, "input_target", None)
        if target:
            explicit = getattr(result, target, None)
            if alias is not None and explicit is not None:
                self.error("Use positional input or --" + target.replace("_", "-") + ", not both")
            if alias is not None:
                setattr(result, target, Path(alias) if target == "html" else alias)
            if target in ("url", "file") and getattr(result, target, None) is None:
                self.error("Provide positional input or --" + target)
        stdin_flags = [
            flag
            for flag in (
                "file",
                "manifest",
                "decisions",
                "apply",
                "review_file",
                "company_file",
                "urls_file",
                "names_file",
            )
            if getattr(result, flag, None) is not None and str(getattr(result, flag)) == "-"
        ]
        if len(stdin_flags) > 1:
            self.error(
                "Only one JSON input may read stdin (-): "
                + ", ".join(("--" + f.replace("_", "-") for f in stdin_flags))
            )
        return result

    def error(self, message):
        topic = getattr(self, "help_topic", None)
        argv = ["python3", str(engine.BASE / "contacts.py")]
        if getattr(self, "error_registry", None):
            argv += ["--registry", str(self.error_registry)]
        argv += ["help"] + ([topic] if topic else [])
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "invalid_arguments",
                    "message": message,
                    "data": {
                        "command": topic,
                        "usage": getattr(self, "command_parsers", {})
                        .get(topic, self)
                        .format_usage()
                        .strip(),
                    },
                    "next_action": {"type": "cli", "argv": argv},
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        self.exit(2)


def build_parser():
    parser = Parser(
        description="Local LinkedIn registry and private message drafts. Saved HTML input only; no browser access or sending.",
        epilog="Roles: hr/developer/founder. CV: bn=backend, fr=frontend/full-stack, pr=application architecture, ai=AI applications/developer tools. JSON output by default; errors go to stderr. One registry writer at a time.",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="Local JSON array file; created on first successful write (default: contacts.json)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    parsers = {}
    parsers["archive-html"] = commands.add_parser(
        "archive-html",
        help="Retry archiving a reviewed inbox HTML after a saved import; never re-imports or marks sends",
    )
    parsers["archive-html"].add_argument("--url", required=True)
    parsers["skip"] = commands.add_parser(
        "skip",
        help="Record an explicit user decision to skip a URL without profile collection or invented role/CV",
    )
    parsers["skip"].add_argument("--url", required=True)
    parsers["skip"].add_argument("--name", help="Required for a contact not yet in the registry")
    parsers["skip"].add_argument(
        "--reason", required=True, help="User's reason for skipping; no inferred profile facts"
    )
    parsers["migrate-resumes"] = commands.add_parser(
        "migrate-resumes",
        help="Persist legacy am to pr code rename, preserving review, sends and priority metadata",
    )
    parsers["company-outreach"] = commands.add_parser(
        "company-outreach",
        help="Persist company_contacted markers from existing sends; show colleagues and contacted people, without changing sent_at",
    )
    parsers["setup"] = commands.add_parser(
        "setup",
        help="Check local candidate, CVs and messages; return onboarding instructions for missing data (read-only)",
    )
    parsers["quota"] = commands.add_parser(
        "quota", help="Show today's import count; daily limit disabled (unlimited), read-only"
    )
    parsers["profile"] = commands.add_parser(
        "profile",
        help="Extract available profile evidence from saved local HTML",
        description="Offline only. Read .html/.htm without JavaScript execution, network requests or browser access. Missing/collapsed content remains unknown.",
    )
    parsers["profile"].add_argument(
        "--html", type=Path, help="Read a saved local .html/.htm profile; never access Chrome"
    )
    parsers["profile"].add_argument(
        "--url", help="Expected profile URL; verify HTML metadata or supply missing identity"
    )
    parsers["profile"].add_argument(
        "--output", type=Path, help="Preserve full snapshot; --summary requires this file"
    )
    parsers["profile"].add_argument(
        "--export-review",
        type=Path,
        help="Export one HTML profile and a clean-context subagent review/import task",
    )
    parsers["collect"] = commands.add_parser(
        "collect",
        help="One-call HTML import: extract URL/evidence/current company, save new contacts as pending, return full evidence; role/CV chosen by agent",
    )
    sub = parsers["collect"]
    sub.add_argument("--url", help="Optional expected URL; otherwise extracted from HTML metadata")
    sub.add_argument(
        "--role",
        choices=engine.ROLES,
        help="Required for a new unreviewed import; reviewed imports get it from --review-file",
    )
    sub.add_argument(
        "--resume",
        choices=engine.RESUMES,
        help="Required for a new unreviewed import; reviewed imports get it from --review-file",
    )
    sub.add_argument(
        "--company", help="Override company extracted from an unambiguous current Experience header"
    )
    sub.add_argument("--notes", help="Short evidence-based interpretation, including gaps")
    sub.add_argument(
        "--html", type=Path, help="Read and save a local .html/.htm profile; no browser access"
    )
    parsers["save-profiles"] = commands.add_parser(
        "save-profiles", help="Offline import of existing historical snapshots; --close is disabled"
    )
    sub = parsers["save-profiles"]
    sub.add_argument("--manifest", type=Path, required=True)
    sub.add_argument(
        "--decisions",
        required=True,
        help="JSON {profiles:[{url,role,resume,company,notes,...}]}; - for stdin",
    )
    parsers["save-profile"] = commands.add_parser(
        "save-profile", help="Save a profile snapshot from file/stdin; create or update a contact"
    )
    sub = parsers["save-profile"]
    sub.add_argument(
        "--file", required=True, help="Snapshot JSON or profile response; use - for stdin"
    )
    sub.add_argument("--url", required=True, help="Expected profile URL; snapshot must match")
    sub.add_argument(
        "--role",
        choices=engine.ROLES,
        help="Required for a new contact; preserves existing value if omitted",
    )
    sub.add_argument(
        "--resume",
        choices=engine.RESUMES,
        help="Required for a new contact; preserves existing value if omitted",
    )
    sub.add_argument(
        "--company", help="Company selected from profile evidence; never guessed by importer"
    )
    sub.add_argument("--notes", help="Concise relevance and factual interpretation")
    for command in ("collect", "save-profile"):
        sub = parsers[command]
        sub.add_argument(
            "--channel",
            choices=engine.CHANNELS,
            help="Optional user-confirmed channel observation, combined with saving",
        )
        sub.add_argument("--previous-message", choices=engine.HISTORY)
        sub.add_argument(
            "--checked-at", help="ISO timestamp for explicitly supplied messaging observations"
        )
    for command in ("profile", "collect"):
        parsers[command].add_argument(
            "--company-html",
            type=Path,
            action="append",
            default=[],
            help="Saved company/careers/vacancy HTML; repeat for multiple sources, no resource fetching",
        )
    for command in ("collect", "save-profile"):
        parsers[command].add_argument(
            "--refresh-sent",
            action="store_true",
            help="Explicitly allow independent reviewed HTML refresh of an existing sent contact; preserve all send metadata; requires --review-file",
        )
        parsers[command].add_argument(
            "--review-file",
            type=Path,
            help="Independent HTML reviewer decision; validate and save contact + review + priority in one write",
        )
    parsers["company-enrich"] = commands.add_parser(
        "company-enrich", help="Atomically enrich existing contacts' company objects from JSON"
    )
    parsers["company-enrich"].add_argument(
        "--file",
        required=True,
        help="JSON with contacts array: url, company object, optional other_companies; - for stdin",
    )
    parsers["add"] = commands.add_parser("add", help="Add a new contact; duplicate URL is an error")
    parsers["update"] = commands.add_parser(
        "update", help="Update contact details; preserve send date"
    )
    for command in ("add", "update"):
        sub = parsers[command]
        sub.add_argument("--url", required=True, help="LinkedIn /in/ profile URL")
        sub.add_argument("--name", required=command == "add", help="Contact name")
        sub.add_argument("--company", help="Company name (optional)")
        sub.add_argument(
            "--notes", help="Profile evidence, vacancy context and source URLs for the reviewer"
        )
        sub.add_argument(
            "--role", choices=engine.ROLES, required=command == "add", help="Recipient type"
        )
        sub.add_argument(
            "--resume", choices=engine.RESUMES, required=command == "add", help="Assigned CV type"
        )
        sub.add_argument(
            "--status",
            choices=engine.STATUSES,
            default="ready" if command == "add" else None,
            help="ready=no recorded connection block (default); contact_required=connect before messaging",
        )
        sub.add_argument(
            "--channel", choices=engine.CHANNELS, help="User-confirmed channel; unknown by default"
        )
        sub.add_argument(
            "--previous-message",
            choices=engine.HISTORY,
            help="Result of checking outgoing history; an empty composer is unknown",
        )
        sub.add_argument(
            "--checked-at",
            help="Observation ISO timestamp with timezone (default: now when checks supplied)",
        )
    for command in ("collect", "save-profile", "add", "update"):
        parsers[command].add_argument(
            "--company-file",
            help="Full company JSON object; mutually exclusive with --company name",
        )
    parsers["get"] = commands.add_parser(
        "get", help="Look up a contact and first send date; missing contact is an error"
    )
    parsers["get"].add_argument("--url", required=True)
    parsers["list"] = commands.add_parser(
        "list", help="List contacts, optionally filtering unrecorded sends, role or CV"
    )
    parsers["list"].add_argument(
        "--unsent", action="store_true", help="Only sent_at=null; check LinkedIn for older messages"
    )
    parsers["list"].add_argument("--role", choices=engine.ROLES)
    parsers["list"].add_argument("--resume", choices=engine.RESUMES)
    parsers["list"].add_argument(
        "--include-contacted-companies",
        action="store_true",
        help="Include company_contacted colleagues hidden by default; inspection only",
    )
    parsers["list"].add_argument(
        "--company-contacted",
        action="store_true",
        help="Show contacts whose company already received outreach to another person",
    )
    parsers["list"].add_argument(
        "--status", choices=engine.STATUSES, help="Filter connection availability"
    )
    parsers["list"].add_argument("--review-status", choices=engine.REVIEW_STATUSES)
    parsers["list"].add_argument(
        "--sendable",
        action="store_true",
        help="Only approved, unsent contacts with checked history and a free channel",
    )
    parsers["list"].add_argument(
        "--format",
        choices=("json", "urls"),
        default="json",
        help="urls returns only canonical URLs in data for deduplication",
    )
    parsers["find"] = commands.add_parser(
        "find",
        help="Read-only local name lookup, including lists; full matches, initials and ambiguity, no LinkedIn access",
    )
    parsers["find"].add_argument(
        "names_positional",
        nargs="*",
        metavar="NAME",
        help="Names, comma-separated names, or a quoted JSON array",
    )
    parsers["find"].add_argument(
        "--names", nargs="+", action="append", help="Names/CSV/JSON; can be repeated"
    )
    parsers["find"].add_argument(
        "--names-file", help="JSON array of names; - reads stdin; do not combine with direct names"
    )
    parsers["top"] = commands.add_parser(
        "top",
        help="Rank approved unsent contacts, excluding contacted companies and returning one person per company; read-only",
    )
    parsers["top"].add_argument("--limit", type=engine.positive_int, default=10)
    parsers["priority"] = commands.add_parser(
        "priority",
        help="Export local priority task or atomically apply subagent judgments; never marks sends",
    )
    action = parsers["priority"].add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--export",
        type=Path,
        help="New package directory with summary pages, evidence and ready task",
    )
    action.add_argument(
        "--apply",
        type=Path,
        help="Completed reviewer/priorities JSON; explicit reasons and evidence hashes required",
    )
    parsers["review-batch"] = commands.add_parser(
        "review-batch", help="Get 10 pending contacts for a subagent; resume an unfinished batch"
    )
    parsers["review-batch"].add_argument(
        "--export",
        type=Path,
        help="Write all evidence pages, reviewer task and decisions template to a new directory",
    )
    parsers["review-batch"].add_argument(
        "--benchmark-report",
        type=Path,
        help="Export an apply command through this initialized benchmark report; benchmark run supplies this automatically",
    )
    parsers["review-batch"].add_argument(
        "--batch-id",
        help="Read this exact issued batch, including completed reviews; never creates a batch",
    )
    parsers["review-batch"].add_argument(
        "--format",
        choices=("json", "agent"),
        default="json",
        help="agent: short reviewer instructions and contacts; json: structured batch (default)",
    )
    parsers["review-batch"].add_argument(
        "--apply",
        metavar="FILE",
        help="Atomically save a JSON file of reviewer decisions; - for stdin",
    )
    parsers["review-batch"].add_argument(
        "--urls-file",
        metavar="FILE",
        help="Create a batch from exactly 10 chosen, pending, unassigned profile URLs (JSON array; - for stdin)",
    )
    parsers["review-batch"].add_argument(
        "--page",
        type=engine.positive_int,
        help="Read one bounded page of full review evidence; requires --batch-id and --format agent. Follow next_page_argv until null",
    )
    parsers["review"] = commands.add_parser(
        "review", help="Record a subagent decision for one contact in an issued batch"
    )
    sub = parsers["review"]
    sub.add_argument("--url", required=True)
    sub.add_argument("--batch-id", required=True, help="ID returned by review-batch")
    sub.add_argument("--decision", required=True, choices=("approved", "skipped"))
    sub.add_argument("--reviewer", required=True, help="Actual reviewing subagent ID/name")
    sub.add_argument(
        "--reason", required=True, help="Evidence-based reason for writing or skipping"
    )
    sub.add_argument(
        "--role", choices=engine.ROLES, help="Correct recipient type as part of this review"
    )
    sub.add_argument(
        "--resume", choices=engine.RESUMES, help="Required for approved: confirm/correct CV type"
    )
    sub.add_argument(
        "--priority",
        type=int,
        choices=range(1, 6),
        help="Required for approved: 1=first wave, 5=low; reason must explain the priority",
    )
    parsers["message"] = commands.add_parser(
        "message",
        help="Draft plus clickable CV link; no channel/history confirmations needed",
        description="JSON includes body and resume_link. --mark-sent records sent using the user-authorised message_request convention after successful generation; default is read-only. --text prints body only. Requires approved and no recorded prior send. Company outreach is returned as a warning; explicit requests remain available.",
    )
    sub = parsers["message"]
    sub.add_argument("--url", required=True, help="Stored contact URL; review is mandatory")
    sub.add_argument(
        "--rewrite",
        action="store_true",
        help="Rewrite a previously requested draft (message_request only), read-only; cannot combine with --mark-sent",
    )
    sub.add_argument(
        "--short",
        action="store_true",
        help="Use the additional short template (body at most 300 characters); full templates remain the default",
    )
    sub.add_argument(
        "--text", action="store_true", help="Print only the message text instead of JSON"
    )
    sub.add_argument(
        "--mark-sent",
        action="store_true",
        help="User convention: record sent and mark company colleagues when this message is requested, after successful rendering",
    )
    sub.add_argument(
        "--allow-paid",
        action="store_true",
        help="Compatibility flag; all drafts are already allowed regardless of channel",
    )
    parsers["mark-sent"] = commands.add_parser(
        "mark-sent",
        help="Record confirmed first send and mark company colleagues; refuse to overwrite an existing date",
    )
    parsers["mark-sent"].add_argument("--url", required=True)
    parsers["mark-sent"].add_argument(
        "--at", help="ISO 8601 time with timezone (default: current UTC time)"
    )
    parsers["mark-sent"].add_argument(
        "--source",
        choices=("user_confirmation", "message_request"),
        default="user_confirmation",
        help="Basis of the record; message_request is the user-authorised bookkeeping convention",
    )
    for command in (
        "profile",
        "collect",
        "save-profile",
        "save-profiles",
        "company-enrich",
        "add",
        "update",
        "get",
        "review",
        "review-batch",
        "mark-sent",
    ):
        parsers[command].add_argument(
            "--summary",
            action="store_true",
            help="Short data without full snapshots; evidence remains in file/registry",
        )
    sub = commands.add_parser("help", help="Show overview, examples, or help for a command")
    sub.add_argument("topic", nargs="?", choices=tuple(parsers), help="Command to describe")
    aliases = {
        **{
            c: "url"
            for c in (
                "get",
                "message",
                "mark-sent",
                "archive-html",
                "add",
                "update",
                "review",
                "skip",
            )
        },
        "profile": "html",
        "collect": "html",
        "save-profile": "file",
        "company-enrich": "file",
    }
    for command, sub in parsers.items():
        sub.help_topic = command
        for action in sub._actions:
            if action.dest == "resume":
                action.type = engine.resume_code
        sub.add_argument(
            "--registry",
            dest="registry_after",
            type=Path,
            default=argparse.SUPPRESS,
            help="Registry path (also accepted before the command)",
        )
        if command in aliases:
            target = aliases[command]
            sub.add_argument(
                "input_alias",
                nargs="?",
                metavar=target.upper(),
                help="Positional alternative to --" + target,
            )
            sub.set_defaults(input_target=target)
            for action in sub._actions:
                if action.dest == target:
                    action.required = False
    parser.command_parsers = parsers
    return (parser, parsers)


def new_batch_action(args, records):
    queue = engine.review_queue(records)
    quota = engine.daily_quota(records)
    if queue["needed_for_new_batch"]:
        action = engine.user_action(
            "https://www.linkedin.com/search/results/people/",
            "Пользователю нужно сохранить HTML следующего профиля в inbox; агент читает локальный файл. Нужно ещё %s неназначенных контактов. Старые pending в партиях сюда не входят."
            % queue["needed_for_new_batch"],
        )
    else:
        action = engine.cli_action(
            args,
            "review-batch",
            "--urls-file",
            "-",
            "--export",
            str(args.registry.resolve().parent / "review-packages" / uuid4().hex),
            "--summary",
        )
        action["stdin"] = json.dumps(queue["candidate_urls"], ensure_ascii=False)
        action["scope"] = "unassigned_pending"
        action["instruction"] = (
            "Готова десятка неназначенных URL; старые партии не затрагиваются. Если задача задаёт другую конкретную когорту, передайте её 10 URL вместо предложенных."
        )
    action["review_queue"] = queue
    action["required_approved_fields"] = list(engine.REQUIRED_APPROVED_FIELDS)
    action["required_reviewer"] = True
    action["daily_quota"] = quota
    return action


def next_for_contact(args, record):
    blocker = engine.draft_blocker(record)
    if blocker and blocker.code == "review_required":
        if record.get("review_batch_id"):
            action = engine.cli_action(
                args,
                "review-batch",
                "--batch-id",
                record["review_batch_id"],
                "--format",
                "agent",
                "--page",
                "1",
            )
            action["type"] = "subagent"
            action["instruction"] = "Передайте команду независимому ревьюеру с чистым контекстом."
            return action
        return new_batch_action(args, engine.request_records(args))
    if blocker:
        return blocker.next_action or engine.stop_action(str(blocker))
    return engine.cli_action(args, "message", "--url", record["linkedin_url"])


def next_action(args, result):
    if args.command == "setup":
        return onboarding.next_action(result)
    if args.command == "migrate-resumes":
        return {
            "type": "agent",
            "instruction": "Report code migration. Reviews, priorities and send history are preserved; use pr for future CV selections.",
        }
    if args.command == "skip":
        return {
            "type": "agent",
            "instruction": "Report skipped by explicit user instruction. No profile review, message or send was performed. Do not fetch missing role/CV.",
        }
    if args.command == "find":
        return {
            "type": "agent",
            "instruction": "Report not_found_names as no name match in the local registry. Show possible_match/ambiguous separately with candidate URLs; do not treat them as confirmed identities or missing contacts. Name lookup does not prove a profile is absent under another name. User saves HTML for selected profiles; no browser, network or registry mutation.",
        }
    if args.command == "priority":
        return (
            {
                "type": "subagent",
                "instruction": "Pass task_file to an independent subagent with clean context; local data only.",
                **result,
            }
            if args.export
            else {
                "type": "cli",
                "argv": engine.cli_action(args, "top", "--limit", "10")["argv"],
                "instruction": "Priorities saved; obtain next top10. No sends marked.",
            }
        )
    if args.command == "archive-html":
        return (
            {
                "type": "cli",
                "argv": result["archive"]["retry_argv"],
                "instruction": "Import is saved; retry only archiving after resolving the reported file issue.",
            }
            if result["archive"]["status"] == "pending"
            else {
                "type": "agent",
                "instruction": "Report archive status. Do not repeat the reviewed import.",
            }
        )
    if args.command == "company-outreach":
        return {
            "type": "agent",
            "instruction": "Company markers persisted. Colleagues keep their own sent_at; top excludes company_contacted. Show contacted names/URLs when explaining exclusions.",
        }
    if args.command == "top":
        return {
            "type": "agent",
            "instruction": "Present this shortlist with priority reasons and CV. Contacted companies are excluded and only one person per company is included; filtering reports exclusions. Ranking is read-only. Only a separate user request for a specific message executes its message_argv and marks the request convention.",
        }
    if args.command == "quota":
        return {
            "type": "agent",
            "instruction": "Daily import limit is disabled. Local HTML imports can continue; quota is diagnostic only.",
            "daily_quota": result,
        }
    if args.command == "save-profiles":
        return dict(new_batch_action(args, engine.request_records(args)), save_complete=True)
    if args.command == "company-enrich":
        return {
            "type": "agent",
            "instruction": "Компании сохранены. pending_urls требуют повторного независимого ревью из-за изменения основных фактов; сайты и источники к тому же имени сами по себе не сбрасывают решение.",
        }
    if args.command == "profile":
        if result.get("review_package"):
            return {
                "type": "subagent",
                "instruction": "Pass task_file to a clean-context HTML reviewer. It owns classification and the atomic reviewed import; use a separate company analyst only when recruiter scope is unclear.",
                **result["review_package"],
            }
        action = {
            "type": "agent",
            "instruction": "Read evidence and gaps from saved HTML, choose role/CV/company, then save-profile. Keep html_file/html_sha256 metadata. Local extraction is not a live visit; missing/collapsed content remains unknown. No browser access is available.",
        }
        if args.output:
            action["snapshot_file"] = str(args.output.resolve())
            action["save_argv"] = engine.cli_action(
                args,
                "save-profile",
                "--file",
                str(args.output.resolve()),
                "--url",
                result["linkedin_url"],
                "--summary",
            )["argv"]
            action["instruction"] += (
                " Полный снимок уже в snapshot_file: передайте его в save_argv, дополнив выбранными --role/--resume/--company. Не импортируйте краткий stdout."
            )
        return action
    if args.command in ("collect", "save-profile"):
        if result.get("review_applied"):
            return {
                "type": "agent",
                "instruction": "Independent HTML review and import saved atomically. Report the contact/review/priority/gaps and archive status. If archive is pending, import is already saved: use only archive.retry_argv, never repeat the import. Do not generate messages or mark sends as part of import.",
            }
        action = next_for_contact(args, result["contact"])
        if action.get("instruction"):
            action["instruction"] += (
                " Полные факты есть в data.contact.profile_snapshot (без --summary); краткие — в observed_profile с --summary. Агент читает только сохранённый HTML; недостающие данные остаются неизвестными до предоставления нового файла."
            )
        return action
    if args.command in ("add", "update", "get", "review", "mark-sent"):
        return next_for_contact(args, result)
    if args.command == "review-batch":
        if result.get("review_package"):
            return {
                "type": "subagent",
                "instruction": "Передайте отдельному ревьюеру с чистым контекстом task_file; все evidence уже в локальных файлах.",
                **result["review_package"],
            }
        if not result["remaining"]:
            if args.apply:
                return {
                    "type": "agent",
                    "instruction": "Ревью партии завершено. Используйте applied_count/remaining/counts этого ответа; повторная перечитка или list ради подтверждения не нужны. Сообщите итог и исправления; отправка требует отдельного поручения.",
                }
            return engine.cli_action(args, "list", "--sendable")
        action = engine.cli_action(
            args,
            "review-batch",
            "--batch-id",
            result["batch_id"],
            "--format",
            "agent",
            "--page",
            "1",
        )
        action.update(
            type="subagent",
            instruction="Передайте команду отдельному ревьюеру с чистым контекстом; собранные снимки уже внутри партии.",
        )
        return action
    if args.command == "message":
        if result.get("variant") == "short":
            return {
                "type": "agent",
                "instruction": "Return ONLY body (maximum 300 characters). No CV link, attachment claim, subject, introduction, send-record confirmation, colleague names or bookkeeping. No automatic follow-up messages. Do not repeat --mark-sent. Report actual errors if drafting fails.",
            }
        return {
            "type": "agent",
            "instruction": "Return ONLY body, followed by the clickable resume_link on a separate line. Keep the local PDF link outside the message body. No introduction, unsolicited subject, send-record confirmation, colleague names or company_outreach diagnostics. company_outreach, warnings and company_outreach_marked are internal bookkeeping; explain them only if separately asked. Do not ask for channel/history confirmations to draft. send_recorded reports the user-authorised message_request convention; do not repeat this mutation. Do not generate messages for colleagues automatically.",
        }
    if args.command == "list":
        candidates = [
            r
            for r in result
            if r["sent_at"] is None
            and r["previous_message"] != "found"
            and (r["review_status"] != "skipped")
            and (not company_outreach.contacted(r))
        ]
        if candidates:
            candidates = sorted(
                candidates,
                key=lambda record: (
                    record["review_status"] != "approved",
                    record["status"] == "contact_required",
                    {"direct": 0, "free_inmail": 0, "unknown": 1, "paid_inmail": 2}[
                        record["channel"]
                    ],
                ),
            )
            return next_for_contact(args, candidates[0])
        return engine.user_action(
            "https://www.linkedin.com/search/results/people/",
            "Подходящих контактов в очереди нет. Пользователь может сохранить следующий профиль как HTML в inbox.",
        )
    return engine.stop_action(
        "Используйте выданный список; не отправляйте сообщения без поручения."
    )


def error_action(args, error):
    if isinstance(error, engine.WorkflowError) and error.next_action:
        return error.next_action
    code = getattr(error, "code", "")
    if code == "browser_login_required":
        return engine.stop_action(
            "LinkedIn требует входа или проверки. Остановите зависимую работу и сообщите пользователю; не повторяйте сбор автоматически."
        )
    if code in (
        "browser_timeout",
        "browser_not_ready",
        "browser_tab_mismatch",
        "browser_tab_missing",
        "active_tab_required",
        "profile_tab_required",
        "profile_mismatch",
    ):
        return {
            "type": "user",
            "instruction": "Check the saved profile HTML and expected URL, then supply the corrected file. No browser access or automatic retry is available.",
        }
    if code == "review_required":
        record = (
            engine.find(engine.request_records(args), engine.canonical_url(args.url))
            if getattr(args, "url", None)
            else None
        )
        return (
            next_for_contact(args, record)
            if record is not None
            else new_batch_action(args, engine.request_records(args))
        )
    if code == "insufficient_contacts":
        return new_batch_action(args, engine.request_records(args))
    if code == "profile_input_required":
        return engine.user_action(
            getattr(args, "url", None) or "https://www.linkedin.com/",
            "Браузер недоступен. Предоставьте сохранённый HTML профиля; агент не меняет настройки и не читает вкладки.",
        )
    return engine.stop_action(
        "Исправьте аргументы или данные по сообщению ошибки. Реестр не заменяйте пустым файлом."
    )


def output_data(args, result):
    if args.command == "list" and args.format == "urls":
        return [record["linkedin_url"] for record in result]
    if not getattr(args, "summary", False):
        return result
    if args.command == "profile":
        snapshot_file = result.get("review_package", {}).get("snapshot_file") or str(
            args.output.resolve()
        )
        return dict(
            engine.observed_profile(result),
            snapshot_file=snapshot_file,
            **{"review_package": result["review_package"]} if result.get("review_package") else {},
        )
    if args.command == "save-profiles":
        return dict(result, is_summary=True)
    if args.command in ("collect", "save-profile"):
        return dict(
            result,
            contact=engine.compact_contact(result["contact"]),
            is_summary=True,
            observed_profile=engine.observed_profile(result["contact"]["profile_snapshot"]),
            review_queue=engine.review_queue(engine.request_records(args)),
        )
    if args.command == "company-enrich":
        return {key: value for (key, value) in result.items() if key != "contacts"}
    if args.command == "review-batch":
        return {
            "is_summary": True,
            "batch_id": result["batch_id"],
            "remaining": result["remaining"],
            "counts": {
                status: sum((record["review_status"] == status for record in result["contacts"]))
                for status in engine.REVIEW_STATUSES
            },
            "required_approved_fields": list(engine.REQUIRED_APPROVED_FIELDS),
            "required_reviewer": True,
            "applied_count": result.get("applied_count", 0),
            "contacts": [engine.compact_contact(record) for record in result["contacts"]],
            **(
                {"review_package": result["review_package"]}
                if "review_package" in result
                else {
                    "handoff_command": result["handoff_command"],
                    "handoff_argv": result["handoff_argv"],
                }
            ),
        }
    return dict(engine.compact_contact(result), is_summary=True)


SUCCESS_CODES = {
    "setup": "setup_status",
    "migrate-resumes": "resumes_migrated",
    "skip": "contact_skipped",
    "find": "name_matches_ready",
    "archive-html": "html_archive_result",
    "company-outreach": "company_outreach_synced",
    "top": "top_contacts_ready",
    "priority": "priorities_ready",
    "quota": "daily_quota_ready",
    "save-profiles": "profiles_saved",
    "company-enrich": "companies_enriched",
    "profile": "profile_captured",
    "collect": "profile_saved",
    "save-profile": "profile_saved",
    "add": "contact_created",
    "update": "contact_updated",
    "get": "contact_found",
    "list": "contacts_listed",
    "review-batch": "batch_ready",
    "review": "review_recorded",
    "message": "message_ready",
    "mark-sent": "send_recorded",
}


def main():
    (parser, parsers) = build_parser()
    args = parser.parse_args()
    if args.command == "help":
        if args.topic:
            parsers[args.topic].print_help()
        else:
            parser.print_help()
            print(
                '\nOffline workflow: user saves LinkedIn profiles as .html/.htm to inbox.\nNo browser access, JavaScript execution or resource downloads.\n  python3 contacts.py setup  # local onboarding status and instructions\n  python3 contacts.py quota\n  python3 contacts.py top --limit 10\n  python3 contacts.py find "Alice Example" "Bob Sample"\n  python3 contacts.py find --names "Alice Example,Bob Sample"\n  python3 contacts.py find --names-file names.json\n  python3 contacts.py company-outreach  # sync company markers from existing sends\n  python3 contacts.py list --company-contacted\n  python3 contacts.py priority --export new-priority-package\n  python3 contacts.py profile --html inbox/profile.html --company-html company.html --export-review new-review --summary\n  python3 contacts.py save-profile --file profile.json --url URL --role hr --resume fr --summary\n  python3 contacts.py collect --html inbox/profile.html --role hr --resume fr\n  python3 contacts.py review-batch --urls-file urls.json --export review-package --summary\n  python3 contacts.py review-batch --apply decisions.json --summary\n  python3 contacts.py list --sendable\n  python3 contacts.py message --url URL\n\nMissing/lazy/collapsed content stays unknown. Save a new HTML file to provide additional information.\nHTML identity is checked against canonical/og:url metadata; --url supplies identity when metadata is missing.\ncaptured_at is extraction time, not live verification. Source file and SHA-256 are preserved.\nRoles: hr/developer/founder. CV: bn=backend, fr=frontend/full-stack, pr=application architecture, ai=AI applications/developer tools.\nNo daily import limit. New HTML requires independent review; legacy pending batches use tens.\nDrafts require approved and no recorded prior send; channel/history unknown and contact_required do not block drafting. Only the user sends.\nInputs: positional URL/local file aliases, --registry before/after command, JSON FILE|- with one stdin input.\nUse full flags; abbreviations are rejected. In a shell quote JSON arrays as one argument.\nJSON contract: ok/code/message/data/next_action; stdout success, stderr errors.\nDetails: README.md. Templates: MESSAGES.md.'
            )
        return 0
    try:
        result = engine.execute(args)
        if isinstance(result, str):
            print(result)
        elif getattr(args, "text", False):
            print(result["body"])
        else:
            code = (
                "reviews_recorded"
                if args.command == "review-batch" and args.apply
                else SUCCESS_CODES[args.command]
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "code": code,
                        "message": "Команда выполнена.",
                        "data": output_data(args, result),
                        "next_action": next_action(args, result),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        return 0
    except settings.InvalidConfig as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "invalid_config",
                    "message": str(error),
                    "data": {"config_file": str(settings.CONFIG_PATH)},
                    "next_action": {
                        "type": "agent",
                        "instructions_file": str(engine.BASE / "ONBOARDING.md"),
                        "instruction": "Fix the reported configuration field without replacing existing personal data. Then run contacts.py setup; help works independently of config.",
                    },
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    except engine.WorkflowError as error:
        action = error_action(args, error)
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": error.code,
                    "message": str(error),
                    "data": error.details,
                    "next_action": action,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "invalid_data" if not isinstance(error, OSError) else "file_error",
                    "message": str(error),
                    "data": {},
                    "next_action": error_action(args, error),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
