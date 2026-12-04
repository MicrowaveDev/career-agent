"""Derived company-level outreach, separate from a contact's own send history."""

import re
import unicodedata
from urllib.parse import urlsplit


def name(value):
    value = value.get("name", "") if isinstance(value, dict) else value or ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def linkedin(value):
    url = value.get("linkedin_url") if isinstance(value, dict) else None
    if not url:
        return None
    parts = urlsplit(url)
    if parts.hostname not in ("linkedin.com", "www.linkedin.com"):
        return None
    match = re.fullmatch(r"/company/([^/]+)/?", parts.path)
    return match.group(1).casefold() if match else None


def same_company(left, right):
    a, b = linkedin(left), linkedin(right)
    if a and b:
        return a == b
    na, nb = name(left), name(right)
    unknown = (
        "",
        "unknown",
        "n/a",
        "none",
        "freelance",
        "freelancer",
        "self-employed",
        "independent",
    )
    return na not in unknown and na == nb


def refresh(records):
    """Rebuild from current primary companies and real local send records; no timestamps invented."""
    sent = [r for r in records if r.get("sent_at") and r.get("sent_company", r.get("company"))]
    changed = 0
    for record in records:
        contacts = []
        if record.get("sent_at") is None and record.get("company"):
            for source in sent:
                if source["linkedin_url"] != record["linkedin_url"] and same_company(
                    record["company"], source.get("sent_company", source.get("company"))
                ):
                    contacts.append(
                        {
                            "name": source["name"],
                            "linkedin_url": source["linkedin_url"],
                            "sent_at": source["sent_at"],
                            "sent_source": source.get("sent_source"),
                            "sent_at_basis": source.get("sent_at_basis"),
                        }
                    )
        contacts.sort(key=lambda c: (c["sent_at"], c["linkedin_url"]))
        value = {"status": "company_contacted", "contacts": contacts} if contacts else None
        if record.get("company_outreach") != value:
            changed += 1
        if value:
            record["company_outreach"] = value
        else:
            record.pop("company_outreach", None)
    return changed


def contacted(record):
    return (record.get("company_outreach") or {}).get("status") == "company_contacted"
