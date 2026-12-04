"""Archive reviewed inbox profiles only after the registry commit."""

import json
import re
from hashlib import sha256
from pathlib import Path


def related_json(path, snapshot):
    if not snapshot.get("linkedin_url") or path.is_symlink() or not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        return False
    if not isinstance(data, dict):
        return False
    envelope = data.get("data")
    envelope = envelope if isinstance(envelope, dict) else {}
    contact = envelope.get("contact")
    contact = contact if isinstance(contact, dict) else {}
    candidates = [data, envelope, contact.get("profile_snapshot"), envelope.get("observed_profile")]
    return any(
        isinstance(item, dict)
        and item.get("html_sha256") == snapshot.get("html_sha256")
        and item.get("linkedin_url") == snapshot.get("linkedin_url")
        for item in candidates
    )


def archive(snapshot, inbox):
    if snapshot.get("source") != "user_saved_html":
        return {"status": "not_applicable"}
    source = Path(snapshot.get("html_file", ""))
    inbox = Path(inbox).resolve()
    if (
        source.is_symlink()
        or source.parent.resolve() != inbox
        or source.suffix.lower() not in (".html", ".htm")
    ):
        return {
            "status": "not_applicable",
            "reason": "Only direct inbox HTML files are archived automatically.",
        }
    fingerprint = snapshot.get("html_sha256", "")
    if not re.fullmatch("[0-9a-f]{64}", fingerprint):
        raise ValueError("Missing valid HTML source hash")
    root = inbox / "archive"
    folder = root / fingerprint
    if root.is_symlink() or folder.is_symlink():
        raise ValueError("Archive paths must not be symlinks")
    target = folder / source.name
    assets = source.with_name(source.stem + "_files")
    target_assets = folder / assets.name
    if target.is_symlink() or target_assets.is_symlink() or assets.is_symlink():
        raise ValueError("HTML and companion paths must not be symlinks")
    if source.exists() and sha256(source.read_bytes()).hexdigest() != fingerprint:
        raise ValueError("HTML changed after review; source kept in inbox")
    if target.exists() and sha256(target.read_bytes()).hexdigest() != fingerprint:
        raise ValueError("Archive destination conflict; no overwrite")
    if not source.exists() and not target.exists():
        raise ValueError("Neither original nor archived HTML exists")
    if source.exists() and target.exists():
        raise ValueError("Both original and archive exist; no overwrite or deletion")
    if assets.exists() and target_assets.exists():
        raise ValueError("Companion directory conflict; no overwrite")
    if assets.exists() and not assets.is_dir():
        raise ValueError("Companion path is not a directory")
    artifacts = [p for p in inbox.glob("*.json") if related_json(p, snapshot)]
    for artifact in artifacts:
        destination = folder / artifact.name
        if destination.exists() or destination.is_symlink():
            raise ValueError("Related JSON destination conflict; no overwrite: " + artifact.name)
    folder.mkdir(parents=True, exist_ok=True)
    # Move resources first; retries can finish moving the HTML without re-importing.
    if assets.exists():
        assets.rename(target_assets)
    if source.exists():
        source.rename(target)
    for artifact in artifacts:
        artifact.rename(folder / artifact.name)
    archived_json = sorted(str(p) for p in folder.glob("*.json") if related_json(p, snapshot))
    return {
        "status": "archived",
        "html_file": str(target),
        "original_html_file": str(source),
        "html_sha256": fingerprint,
        "assets_directory": str(target_assets) if target_assets.exists() else None,
        "related_json_files": archived_json,
    }
