"""Draft, approve and send emails, and record calls, inside strict limits."""

from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .compose import email
from .config import Campaign
from .store import Store, now

OUTCOMES = {"no_answer", "call_back", "interested", "not_interested", "do_not_call"}
Sender = Callable[[dict, str, str], None]


def draft(store: Store, campaign: Campaign, minimum_score: int = 50) -> int:
    """Write the first email for every new lead that scores high enough."""
    leads = store.rows("SELECT * FROM leads WHERE status = 'new' AND score >= ? ORDER BY score DESC, id", minimum_score)
    for lead in leads:
        subject, body = email(lead, campaign, 0)
        store.run(
            "INSERT INTO emails (lead_id, step, subject, body, due) VALUES (?, 0, ?, ?, ?)",
            lead["id"], subject, body, now().isoformat(),
        )
        store.run("UPDATE leads SET status = 'drafted' WHERE id = ?", lead["id"])
    return len(leads)


def approve(store: Store, email_id: int) -> bool:
    return bool(store.run("UPDATE emails SET status = 'approved' WHERE id = ? AND status = 'draft'", email_id))


def send_due(store: Store, campaign: Campaign, sender: Sender, at: datetime | None = None) -> dict:
    """Send approved emails that are due, up to the daily limit, and draft the next follow-up for each."""
    at = at or now()
    since = (at - timedelta(days=1)).isoformat()
    used = store.rows("SELECT COUNT(*) AS n FROM emails WHERE status = 'sent' AND sent_at > ?", since)[0]["n"]
    waiting = store.rows(
        "SELECT * FROM emails WHERE status = 'approved' AND due <= ? ORDER BY due, id LIMIT ?",
        at.isoformat(), max(0, campaign.daily_limit - used),
    )
    result = {"sent": 0, "failed": 0, "blocked": 0}
    for item in waiting:
        lead = store.lead(item["lead_id"])
        if store.opted_out(lead):  # checked again here in case the opt-out came from another list
            store.opt_out(lead["id"], "already opted out")
            result["blocked"] += 1
            continue
        try:
            sender(lead, item["subject"], item["body"])
        except OSError:  # covers network and SMTP errors
            store.run("UPDATE emails SET status = 'failed' WHERE id = ?", item["id"])
            result["failed"] += 1
            continue
        store.run("UPDATE emails SET status = 'sent', sent_at = ? WHERE id = ?", at.isoformat(), item["id"])
        store.run("UPDATE leads SET status = 'contacted' WHERE id = ?", lead["id"])
        result["sent"] += 1

        step = item["step"] + 1
        if step <= len(campaign.follow_up_days):
            subject, body = email(lead, campaign, step)
            due = at + timedelta(days=campaign.follow_up_days[step - 1])
            store.run(
                "INSERT OR IGNORE INTO emails (lead_id, step, subject, body, due) VALUES (?, ?, ?, ?, ?)",
                lead["id"], step, subject, body, due.isoformat(),
            )
    return result


def record_reply(store: Store, lead_id: int, text: str) -> str:
    """Stop follow-ups after any reply. A reply that asks to stop blocks the contact for good."""
    words = text.strip().lower()
    if words.split()[:1] in (["stop"], ["stop."], ["unsubscribe"]) or "remove me" in words or "don't contact" in words:
        store.opt_out(lead_id, "asked by email")
        return "opted_out"
    store.stop_emails(lead_id, "replied")
    return "replied"


def can_call(lead: dict, at: datetime | None = None) -> tuple[bool, str]:
    """Allow calls only from 9:00 to 18:00 on weekdays where the lead is."""
    if not lead["phone"]:
        return False, "No phone number"
    if lead["status"] == "opted_out":
        return False, "Asked not to be contacted"
    try:
        local = (at or now()).astimezone(ZoneInfo(lead["timezone"]))
    except (ZoneInfoNotFoundError, ValueError):
        return False, "Time zone missing"
    if local.weekday() > 4 or not 9 <= local.hour < 18:
        return False, f"Outside calling hours ({local:%a %H:%M} there)"
    return True, f"OK to call ({local:%a %H:%M} there)"


def record_call(store: Store, lead_id: int, outcome: str, notes: str = "") -> None:
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome '{outcome}'")
    store.lead(lead_id)
    store.run("INSERT INTO calls (lead_id, outcome, notes, at) VALUES (?, ?, ?, ?)", lead_id, outcome, notes, now().isoformat())
    if outcome == "do_not_call":
        store.opt_out(lead_id, "asked on a call")
    elif outcome in ("interested", "not_interested"):
        store.stop_emails(lead_id, outcome)
