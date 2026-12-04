#!/usr/bin/env python3
"""Small benchmark harness; registry mutations are delegated to contacts.py."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import contacts, settings

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE
PHASES = (
    "collection_start",
    "collection_end",
    "review_dispatch",
    "review_applied",
    "review_complete",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mark(report, phase):
    path = report / "phase-times.json"
    phases = json.loads(path.read_text())
    if phase in phases:
        raise ValueError("Phase already recorded: " + phase)
    phases[phase] = now()
    write(path, phases)


def initialize(report, registry, cohort_file=None):
    settings.ensure_loaded()
    if report.exists() and any(report.iterdir()):
        raise ValueError("Use a new empty report directory")
    raw = registry.read_bytes() if registry.exists() else b"[]\n"
    contacts.read_registry(registry)
    rows = json.loads(raw)
    cohort = json.loads(Path(cohort_file).read_text()) if cohort_file else None
    if cohort is not None:
        if (
            not isinstance(cohort, list)
            or not cohort
            or len(set(cohort)) != len(cohort)
            or not set(cohort).issubset(row["linkedin_url"] for row in rows)
        ):
            raise ValueError(
                "Refresh cohort must contain a nonempty array of unique existing canonical URLs"
            )
    if not isinstance(rows, list) or len({row["linkedin_url"] for row in rows}) != len(rows):
        raise ValueError("Baseline must be an array of unique contacts")
    report.mkdir(parents=True, exist_ok=True)
    (report / "baseline.json").write_bytes(raw)
    write(
        report / "benchmark-meta.json",
        {
            "started_at": now(),
            "registry": str(registry.resolve()),
            "baseline_count": len(rows),
            "cohort_urls": cohort,
            "mode": "refresh" if cohort else "new",
            "files": {
                str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(BASE.glob("*.py"))
                + sorted((BASE / "career_agent").rglob("*.py"))
                + [BASE / "AGENTS.md"]
            },
        },
    )
    write(report / "phase-times.json", {"collection_start": now()})
    return {
        "baseline_count": len(rows),
        "report": str(report),
        "daily_quota": contacts.daily_quota(rows),
    }


def decode_result(result):
    """Respect the CLI's stdout-success/stderr-error contract, never mask a failure."""
    stream = result.stderr if result.returncode else result.stdout
    try:
        payload = json.loads(stream)
    except ValueError:
        return {
            "ok": False,
            "code": "process_error" if result.returncode else "protocol_error",
            "message": "Process did not return a JSON envelope; inspect saved stdout/stderr.",
            "data": {"returncode": result.returncode},
            "next_action": {"type": "stop"},
        }
    if (
        not isinstance(payload, dict)
        or type(payload.get("ok")) is not bool
        or payload["ok"] != (result.returncode == 0)
    ):
        return {
            "ok": False,
            "code": "protocol_error",
            "message": "Exit code and JSON envelope disagree.",
            "data": {"returncode": result.returncode},
            "next_action": {"type": "stop"},
        }
    return payload


def run_command(report, label, arguments, before=None, after=None, input_file=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", label):
        raise ValueError("Label must contain only letters, numbers, - or _")
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    if not arguments or arguments[0] not in (
        "help",
        "quota",
        "find",
        "archive-html",
        "company-outreach",
        "priority",
        "profile",
        "collect",
        "save-profile",
        "save-profiles",
        "list",
        "get",
        "review-batch",
        "review",
    ):
        raise ValueError(
            "Expected an outreach collection/review command; messaging is outside benchmark scope"
        )
    if "--registry" in arguments or any(arg.startswith("--registry=") for arg in arguments):
        raise ValueError("Registry is fixed by benchmark init")
    outputs = [report / (label + suffix) for suffix in (".stdout", ".stderr", ".json")]
    if any(path.exists() for path in outputs):
        raise ValueError(
            "Label already used; inspect its result, never automatically repeat a mutation"
        )
    for flag in ("--manifest", "--output", "--export", "--export-review"):
        target = next(
            (arg.split("=", 1)[1] for arg in arguments if arg.startswith(flag + "=")), None
        )
        if flag in arguments and arguments.index(flag) + 1 < len(arguments):
            target = arguments[arguments.index(flag) + 1]
        if target and Path(target).resolve() in [path.resolve() for path in outputs]:
            raise ValueError(
                "Command output/manifest conflicts with benchmark label artifacts; choose distinct names (label preload-01, manifest tabs-01.json)"
            )
    phases = json.loads((report / "phase-times.json").read_text())
    if any(phase in phases for phase in (before, after) if phase) or (before and before == after):
        raise ValueError("Phase already recorded or repeated")
    meta = json.loads((report / "benchmark-meta.json").read_text())
    if arguments[0] == "review-batch" and any(
        arg == "--export" or arg.startswith("--export=") for arg in arguments
    ):
        if any(
            arg == "--benchmark-report" or arg.startswith("--benchmark-report=")
            for arg in arguments
        ):
            raise ValueError(
                "benchmark run supplies --benchmark-report automatically; omit the manual override"
            )
        arguments = [*arguments, "--benchmark-report", str(report.resolve())]
    argv = [sys.executable, str(BASE / "contacts.py"), "--registry", meta["registry"], *arguments]
    content = Path(input_file).read_text() if input_file else None
    if before:
        mark(report, before)
    started, tick = now(), time.monotonic()
    write(
        outputs[2],
        {
            "ok": False,
            "code": "process_started",
            "message": "Outcome not confirmed; inspect registry/result before retrying.",
            "argv": argv,
        },
    )
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            **({"stdin": subprocess.DEVNULL} if content is None else {"input": content}),
        )
    except OSError as error:
        result = subprocess.CompletedProcess(argv, 127, "", str(error))
    outputs[0].write_text(result.stdout, encoding="utf-8")
    outputs[1].write_text(result.stderr, encoding="utf-8")
    plain = (
        arguments[0] == "help"
        or "--script" in arguments
        or "--format=agent" in arguments
        or (
            "--format" in arguments
            and arguments[arguments.index("--format") + 1 :][:1] == ["agent"]
        )
    )
    payload = (
        {
            "ok": True,
            "code": "text_saved",
            "data": {
                "output_file": str(outputs[0]),
                "text": result.stdout,
                "characters": len(result.stdout),
            },
        }
        if plain and result.returncode == 0
        else decode_result(result)
    )
    write(outputs[2], payload)
    with (report / "commands.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "label": label,
                    "argv": argv,
                    "started_at": started,
                    "finished_at": now(),
                    "seconds": round(time.monotonic() - tick, 3),
                    "returncode": result.returncode,
                    "ok": payload["ok"],
                    "code": payload["code"],
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    if after and payload["ok"]:
        mark(report, after)
    return payload, result.returncode or (0 if payload["ok"] else 1)


def finish(report, expected_new):
    meta = json.loads((report / "benchmark-meta.json").read_text())
    phases = json.loads((report / "phase-times.json").read_text())
    if "review_dispatch" in phases and "review_complete" not in phases:
        mark(report, "review_complete")  # Invoke immediately after the reviewer actually completes.
    baseline = json.loads((report / "baseline.json").read_text())
    contacts.read_registry(Path(meta["registry"]))
    registry_path = Path(meta["registry"])
    records = json.loads(registry_path.read_text()) if registry_path.exists() else []
    old = {row["linkedin_url"]: row for row in baseline}
    actual = {row["linkedin_url"]: row for row in records}
    added = [row for row in records if row["linkedin_url"] not in old]
    cohort = meta.get("cohort_urls")
    new = [actual[url] for url in cohort if url in actual] if cohort else added
    checks = {
        "baseline_unchanged": all(
            actual.get(url) == row for url, row in old.items() if not cohort or url not in cohort
        ),
        "unique_urls": len(actual) == len(records),
        "expected_cohort_count": len(new) == (len(cohort) if cohort else expected_new),
        "registry_membership": set(actual) == set(old) if cohort else True,
        "files_frozen": all(
            hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
            for path, digest in meta["files"].items()
        ),
        "saved_html_snapshots": all(
            row.get("profile_snapshot", {}).get("source") == "user_saved_html"
            and row["profile_snapshot"].get("linkedin_url") == row["linkedin_url"]
            for row in new
        ),
        "review_batches_preserved": all(
            row.get("review_batch_id") == old[row["linkedin_url"]].get("review_batch_id")
            for row in new
        )
        if cohort
        else True,
        "review_complete": all(
            row.get("review_status") in ("approved", "skipped")
            and row.get("review", {}).get("reviewer")
            for row in new
        ),
        "unsent": all(row.get("sent_at") is None for row in new),
    }
    result = {
        "ok": all(checks.values()),
        "checks": checks,
        "baseline_count": len(baseline),
        "final_count": len(records),
        "new_count": len(added),
        "cohort_count": len(new),
        "mode": meta.get("mode", "new"),
        "reviews": dict(Counter(row.get("review_status") for row in new)),
        "roles": dict(Counter(row["role"] for row in new)),
        "resumes": dict(Counter(row["resume"] for row in new)),
        "website_known": sum(
            isinstance(row.get("company"), dict) and bool(row["company"].get("website"))
            for row in new
        ),
    }
    qualities = [contacts.capture_quality(row.get("profile_snapshot", {})) for row in new]
    result["capture_quality"] = {
        "statuses": dict(Counter(quality["status"] for quality in qualities)),
        "sections_present": {
            field: sum(
                bool(row.get("profile_snapshot", {}).get("evidence", {}).get(field)) for row in new
            )
            for field in ("top_card", "about", "experience", "education")
        },
        "gaps": {
            row["linkedin_url"]: quality["gaps"]
            for row, quality in zip(new, qualities)
            if quality["gaps"]
        },
    }
    # Audit saved local observations independently from the final registry.
    raw, failed = {}, set()
    started = datetime.fromisoformat(meta["started_at"].replace("Z", "+00:00"))
    ended = datetime.now(timezone.utc)

    def fresh(snapshot):
        try:
            captured = datetime.fromisoformat(snapshot["captured_at"].replace("Z", "+00:00"))
            lower = started.replace(microsecond=0) if captured.microsecond == 0 else started
            return lower <= captured <= ended
        except (KeyError, ValueError, TypeError):
            return False

    if (report / "commands.jsonl").exists():
        for line in (report / "commands.jsonl").read_text().splitlines():
            command = json.loads(line)
            if not command.get("ok"):
                continue
            payload = json.loads((report / (command["label"] + ".json")).read_text()).get(
                "data", {}
            )
            if not isinstance(payload, dict):
                continue
            candidates = [payload, (payload.get("contact") or {}).get("profile_snapshot")]
            source = payload.get("snapshot_file") or (payload.get("review_package") or {}).get(
                "snapshot_file"
            )
            if source and Path(source).is_file():
                candidates.append(json.loads(Path(source).read_text()))
            for snapshot in candidates:
                if (
                    isinstance(snapshot, dict)
                    and snapshot.get("source") == "user_saved_html"
                    and snapshot.get("linkedin_url")
                    and fresh(snapshot)
                ):
                    raw[snapshot["linkedin_url"]] = snapshot
    audit = {
        "fresh": [],
        "retained_previous": [],
        "restored": [],
        "failed": [],
        "lost_sections": {},
    }
    for row in new:
        url = row["linkedin_url"]
        stored = row.get("profile_snapshot", {})
        previous = old.get(url, {}).get("profile_snapshot", {})
        if fresh(stored):
            audit["fresh"].append(url)
        elif url in raw:
            audit["restored"].append(url)
        else:
            audit["retained_previous"].append(url)
        if url in failed and url not in raw:
            audit["failed"].append(url)
        observed = raw.get(url, stored if fresh(stored) else {})
        lost = [
            key
            for key in ("top_card", "about", "experience")
            if previous.get("evidence", {}).get(key) and not observed.get("evidence", {}).get(key)
        ]
        if lost:
            audit["lost_sections"][url] = lost
    audit["counts"] = {
        key: len(audit[key]) for key in ("fresh", "retained_previous", "restored", "failed")
    }
    audit["fresh_raw_count"] = sum(row["linkedin_url"] in raw for row in new)
    audit["raw_sections_present"] = {
        key: sum(bool(raw.get(row["linkedin_url"], {}).get("evidence", {}).get(key)) for row in new)
        for key in ("top_card", "about", "experience", "education")
    }
    result["freshness"] = audit
    checks["fresh_cohort"] = len(audit["fresh"]) == len(new) and bool(new)
    checks["no_lost_sections"] = not audit["lost_sections"]
    result["ok"] = all(checks.values())

    write(
        report / ("cohort-urls.json" if cohort else "new-urls.json"),
        [row["linkedin_url"] for row in new],
    )
    write(report / "verification.json", result)
    phases = json.loads((report / "phase-times.json").read_text())
    phases["verification_end"] = now()
    write(report / "phase-times.json", phases)
    result["phase_times"] = phases
    (report / "summary.txt").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init", help="Freeze baseline/code and start collection timing in a new report directory"
    )
    init.add_argument("report", type=Path)
    init.add_argument("--registry", type=Path, default=BASE / "contacts.json")
    init.add_argument(
        "--cohort-file",
        type=Path,
        help="Refresh/remeasure these existing URLs; preserve all other records and registry membership",
    )
    run = commands.add_parser(
        "run",
        help="Run contacts.py once, save both streams, record actual CLI calls and return its result",
    )
    run.add_argument("--mark-before", choices=PHASES)
    run.add_argument("--mark-after", choices=PHASES)
    run.add_argument(
        "--input-file", help="Send this file as stdin; no stdin is inherited by default"
    )
    run.add_argument("report", type=Path)
    run.add_argument("label")
    run.add_argument("args", nargs=argparse.REMAINDER)
    done = commands.add_parser(
        "finish",
        help="After reviewer completion, verify baseline/new cohort and write one report; never mutates registry",
    )
    done.add_argument("report", type=Path)
    done.add_argument("--expected-new", type=int, default=10)
    args = parser.parse_args()
    try:
        settings.ensure_loaded()
        if args.command == "init":
            result, code = initialize(args.report.resolve(), args.registry, args.cohort_file), 0
        elif args.command == "run":
            result, code = run_command(
                args.report.resolve(),
                args.label,
                args.args,
                args.mark_before,
                args.mark_after,
                args.input_file,
            )
        else:
            result = finish(args.report.resolve(), args.expected_new)
            code = 0 if result["ok"] else 1
        print(json.dumps(result, ensure_ascii=False))
        return code
    except (ValueError, OSError, KeyError) as error:
        print(
            json.dumps(
                {"ok": False, "code": "benchmark_error", "message": str(error)}, ensure_ascii=False
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
