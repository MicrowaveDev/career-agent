"""Read-only setup checks; missing personal material is never replaced with examples."""

import json
from pathlib import Path
from string import Formatter

ROLES = ("hr", "developer", "founder")
FIELDS = {
    "greeting",
    "company_phrase",
    "candidate_name",
    "location",
    "years_experience",
    "work_authorization_phrase",
}


def messages_path(base, config_path, config):
    value = config.get("messages_file")
    if value:
        path = Path(value).expanduser()
        return path if path.is_absolute() else config_path.parent / path
    local = config_path.parent / "messages.local.json"
    legacy = config_path.parent / "messages.json"
    return legacy if not local.exists() and legacy.is_file() else local


def status(base, config_path, config, candidate, resumes, resume=None, renderer=None):
    missing = []
    if not config_path.is_file():
        missing.append("config.json")
    for key in ("name", "location"):
        if not isinstance(candidate.get(key), str) or not candidate[key].strip():
            missing.append("candidate." + key)
    configured = config.get("resumes", {})
    if not isinstance(configured, dict):
        configured = {}
    codes = [resume] if resume else [code for code in resumes if configured.get(code)]
    if not codes:
        missing.append("resumes: provide at least one CV and configure its code/PDF/source")
    for code in codes:
        entry = configured.get(code)
        if not isinstance(entry, dict) or not entry.get("pdf"):
            missing.append("resumes.%s.pdf: configure a supplied PDF" % code)
        elif not resumes[code].is_file():
            missing.append("resumes.%s.pdf: file not found (%s)" % (code, resumes[code]))
        if isinstance(entry, dict) and entry.get("source"):
            source = Path(entry["source"]).expanduser()
            source = source if source.is_absolute() else config_path.parent / source
            if not source.is_file():
                missing.append("resumes.%s.source: file not found (%s)" % (code, source))
    path = messages_path(base, config_path, config)
    templates = {}
    try:
        templates = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(templates, dict):
            raise ValueError("expected a role/CV object")
    except (OSError, ValueError) as error:
        missing.append("messages_file: " + str(error))
        templates = {}
    for role in ROLES:
        variants = templates.get(role)
        for code in codes:
            template = variants.get(code) if isinstance(variants, dict) else None
            before_template = len(missing)
            for key in ("body", "short_body"):
                value = template.get(key) if isinstance(template, dict) else None
                prefix = "messages.%s.%s.%s" % (role, code, key)
                if not isinstance(value, str) or not value.strip():
                    missing.append(prefix + ": provide a verified draft")
                    continue
                try:
                    for _, field, spec, conversion in Formatter().parse(value):
                        if field is None:
                            continue
                        if field not in FIELDS or spec or conversion:
                            raise ValueError("unsupported placeholder: " + field)
                        if field == "years_experience" and candidate.get(field) is None:
                            missing.append("candidate.years_experience: required by " + prefix)
                except ValueError as error:
                    missing.append(prefix + ": " + str(error))
            if (
                isinstance(template, dict)
                and template.get("subject") is not None
                and not isinstance(template["subject"], str)
            ):
                missing.append("messages.%s.%s.subject: use text or null" % (role, code))
            if renderer and len(missing) == before_template:
                try:
                    for name, company in (
                        ("Alex", "Example Inc"),
                        ("Longname" * 100, "Company" * 100),
                    ):
                        contact = {"name": name, "company": {"name": company}}
                        renderer(template, contact)
                        renderer(template, contact, short=True)
                except (ValueError, KeyError) as error:
                    missing.append("messages.%s.%s: %s" % (role, code, error))
    return {
        "ready": not missing,
        "missing": missing,
        "resume_codes": codes,
        "config_file": str(config_path),
        "messages_file": str(path),
        "instructions_file": str(base / "ONBOARDING.md"),
    }


def next_action(result):
    if result["ready"]:
        return {
            "type": "agent",
            "instruction": "Local setup is ready. Continue the requested workflow; no sends or imports were performed.",
        }
    return {
        "type": "agent",
        "instructions_file": result["instructions_file"],
        "instruction": "Read instructions_file. Request missing CVs, candidate goals and message examples from the user; fill private configuration and drafts only from supplied materials. Run contacts.py setup again. Do not invent qualifications, overwrite existing data or mark sends.",
        "missing": result["missing"],
    }
