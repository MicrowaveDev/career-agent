"""Read-only name lookup; names suggest candidates, never establish profile identity."""

import csv
import json
import unicodedata


def parse_names(values):
    """Accept argv names, CSV strings, or one complete/fragmented JSON array."""
    if not values:
        raise ValueError(
            'Provide names, --names, or --names-file FILE; e.g. find "Alice Sample" "Bob Sample"'
        )
    joined = " ".join(values).strip()
    if joined.startswith("["):
        try:
            names = json.loads(joined)
        except json.JSONDecodeError as error:
            raise ValueError(
                "Invalid JSON name array; quote the whole array in a shell, or pass it as one argv item"
            ) from error
        if (
            not isinstance(names, list)
            or not names
            or any(not isinstance(n, str) or not tokens(n) for n in names)
        ):
            raise ValueError("JSON names must be a nonempty array of nonempty strings")
        return names
    names = []
    for value in values:
        try:
            parts = next(csv.reader([value], skipinitialspace=True, strict=True))
        except csv.Error as error:
            raise ValueError("Invalid comma-separated names: " + str(error)) from error
        if any(not part.strip() or not tokens(part) for part in parts):
            raise ValueError("Name list contains an empty name; remove extra commas")
        names.extend(part.strip() for part in parts)
    return names


def tokens(value):
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(c for c in value if not unicodedata.combining(c))
    return "".join(c if c.isalnum() else " " for c in value).split()


def possible(query, candidate):
    # Ordered name parts, allowing omitted middle names and single-letter initials.
    remaining = iter(candidate)
    return all(
        any(part == item or (len(part) == 1 and item.startswith(part)) for item in remaining)
        for part in query
    )


def lookup(records, names):
    if (
        not isinstance(names, list)
        or not names
        or any(not isinstance(n, str) or not tokens(n) for n in names)
    ):
        raise ValueError("Expected a nonempty array of names, each containing letters or digits")
    results = []
    for query in names:
        wanted = tokens(query)
        exact = [r for r in records if tokens(r["name"]) == wanted]
        matched = exact or [r for r in records if possible(wanted, tokens(r["name"]))]
        status = (
            ("found" if len(exact) == 1 else "ambiguous")
            if exact
            else (
                "possible_match" if len(matched) == 1 else "ambiguous" if matched else "not_found"
            )
        )
        matches = []
        for record in matched:
            keys = (
                "name",
                "linkedin_url",
                "company",
                "role",
                "resume",
                "review_status",
                "priority",
                "sent_at",
                "company_outreach",
            )
            matches.append({k: record[k] for k in keys if k in record})
        results.append(
            {
                "query": query,
                "status": status,
                "match_type": "normalized_full_name"
                if exact
                else "name_parts_or_initials"
                if matched
                else None,
                "matches": matches,
            }
        )
    return {
        "queried_count": len(results),
        "counts": {
            s: sum(r["status"] == s for r in results)
            for s in ("found", "possible_match", "ambiguous", "not_found")
        },
        "not_found_names": [r["query"] for r in results if r["status"] == "not_found"],
        "results": results,
        "identity_verified": False,
    }
