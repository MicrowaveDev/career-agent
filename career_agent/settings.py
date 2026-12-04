"""Validated local candidate configuration, loaded explicitly after CLI parsing."""

import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = (
    Path(os.environ.get("CAREER_AGENT_CONFIG", ROOT / "config.json")).expanduser().resolve()
)
RESUME_CODES = ("bn", "fr", "pr", "ai")
CONFIG = {}
CANDIDATE = {}
RESUMES = {code: CONFIG_PATH.parent / "resumes" / (code + ".pdf") for code in RESUME_CODES}
_loaded = False


class InvalidConfig(ValueError):
    """An invalid user configuration; never a registry or source-file failure."""


def local_path(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else CONFIG_PATH.parent / path


def validate_config(value):
    if not isinstance(value, dict):
        raise InvalidConfig("config.json must be an object")
    candidate = value.get("candidate", {})
    resumes = value.get("resumes", {})
    if not isinstance(candidate, dict):
        raise InvalidConfig("candidate must be an object")
    if not isinstance(resumes, dict):
        raise InvalidConfig("resumes must be an object")
    for key in ("name", "location", "work_authorization", "target_role", "preferences", "summary"):
        if key in candidate and not isinstance(candidate[key], str):
            raise InvalidConfig("candidate.%s must be text" % key)
    years = candidate.get("years_experience")
    if years is not None and (type(years) not in (int, float) or not 0 <= years <= 100):
        raise InvalidConfig("candidate.years_experience must be a number from 0 to 100 or null")
    for code, entry in resumes.items():
        if code not in RESUME_CODES:
            raise InvalidConfig("Unsupported resume code: %s; use bn, fr, pr or ai" % code)
        if not isinstance(entry, dict):
            raise InvalidConfig("resumes.%s must be an object" % code)
        for key in ("pdf", "source"):
            if key in entry and entry[key] is not None and not isinstance(entry[key], str):
                raise InvalidConfig("resumes.%s.%s must be a local path or null" % (code, key))
    if value.get("messages_file") is not None and not isinstance(value["messages_file"], str):
        raise InvalidConfig("messages_file must be a local path or null")
    zone = value.get("timezone", "UTC")
    if not isinstance(zone, str) or not zone:
        raise InvalidConfig("timezone must be an IANA zone such as UTC")
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise InvalidConfig("Unknown IANA timezone: " + zone) from error
    return value


def ensure_loaded():
    """Validate before publishing settings or allowing application mutations."""
    global _loaded
    if _loaded:
        return
    try:
        value = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    except (OSError, ValueError) as error:
        raise InvalidConfig("Cannot read config.json: " + str(error)) from error
    validate_config(value)
    # Replace dictionary contents in place so consumers share one configuration.
    paths = {
        code: local_path(
            value.get("resumes", {}).get(code, {}).get("pdf") or "resumes/%s.pdf" % code
        )
        for code in RESUME_CODES
    }
    CONFIG.update(value)
    CANDIDATE.update(value.get("candidate", {}))
    RESUMES.update(paths)
    _loaded = True


def review_context():
    ensure_loaded()
    return (
        "Use the candidate goals and CV sources below. Do not invent missing qualifications or preferences.\n"
        + json.dumps(
            {
                "candidate": CANDIDATE,
                "resumes": {
                    code: {
                        **CONFIG["resumes"][code],
                        "pdf": str(path),
                        "source": str(local_path(CONFIG["resumes"][code]["source"]))
                        if CONFIG["resumes"][code].get("source")
                        else None,
                    }
                    for code, path in RESUMES.items()
                    if code in CONFIG.get("resumes", {})
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
