"""Import leads from CSV and score how well they fit the campaign."""

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .config import Campaign
from .store import Store

FIELDS = ("name", "company", "industry", "city", "country", "phone", "website", "timezone")
_EMAIL = re.compile(r"^[^@\s,;<>]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
_NO_REPLY = re.compile(r"^(no-?reply|donotreply|postmaster|abuse|mailer-daemon)@")


@dataclass
class ImportResult:
    added: int = 0
    skipped: list[str] = field(default_factory=list)


def score(lead: dict, campaign: Campaign) -> tuple[int, list[str]]:
    """Score from 0 to 100 with a plain reason for every point given."""
    rules = [
        (40, "target industry", any(i.lower() in lead["industry"].lower() for i in campaign.industries)),
        (25, "target country", lead["country"].lower() in (c.lower() for c in campaign.countries)),
        (15, "named contact", bool(lead["name"])),
        (10, "has a phone number", bool(lead["phone"])),
        (10, "has a website", bool(lead["website"])),
    ]
    met = [(points, reason) for points, reason, ok in rules if ok]
    return sum(points for points, _ in met), [f"{reason} +{points}" for points, reason in met]


def import_csv(lines: Iterable[str], store: Store, campaign: Campaign) -> ImportResult:
    result = ImportResult()
    reader = csv.DictReader(lines)
    headers = {h: h.strip().lower() for h in reader.fieldnames or []}
    if "email" not in headers.values():
        raise ValueError("the CSV needs an 'email' column")

    for number, raw in enumerate(reader, start=2):
        row = {headers[k]: (v or "").strip() for k, v in raw.items() if k in headers}
        lead = {f: row.get(f, "") for f in FIELDS} | {"email": row["email"].lower()}
        if not _EMAIL.match(lead["email"]):
            result.skipped.append(f"line {number}: '{lead['email']}' is not a valid email")
        elif _NO_REPLY.match(lead["email"]):
            result.skipped.append(f"line {number}: {lead['email']} does not accept replies")
        elif store.opted_out(lead):
            result.skipped.append(f"line {number}: {lead['email']} has opted out")
        elif store.rows("SELECT 1 FROM leads WHERE email = ?", lead["email"]):
            result.skipped.append(f"line {number}: {lead['email']} is already in the list")
        else:
            points, reasons = score(lead, campaign)
            columns = ("email", *FIELDS)
            store.run(
                f"INSERT INTO leads ({', '.join(columns)}, score, reasons) VALUES ({', '.join('?' * (len(columns) + 2))})",
                *(lead[c] for c in columns), points, ", ".join(reasons),
            )
            result.added += 1
    return result
