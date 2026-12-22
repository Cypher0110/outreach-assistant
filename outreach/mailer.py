"""Deliver emails, or save them as files when testing."""

import os
import re
import smtplib
from email.message import EmailMessage
from pathlib import Path

from .campaign import Sender
from .config import Campaign


def build(campaign: Campaign, lead: dict, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = f"{campaign.sender_name} <{campaign.sender_email}>"
    message["To"] = lead["email"]
    message["Subject"] = re.sub(r"\s+", " ", subject)
    message["List-Unsubscribe"] = f"<mailto:{campaign.sender_email}?subject=STOP>"
    message.set_content(body)
    return message


def to_folder(campaign: Campaign, folder: str | Path) -> Sender:
    """Practice mode: write .eml files instead of sending anything."""
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)

    def send(lead: dict, subject: str, body: str) -> None:
        count = len(list(path.glob("*.eml"))) + 1
        (path / f"{count:04d}-lead-{lead['id']}.eml").write_bytes(bytes(build(campaign, lead, subject, body)))

    return send


def by_smtp(campaign: Campaign) -> Sender:
    host, user, password = (os.environ[k] for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))
    port = int(os.environ.get("SMTP_PORT", "587"))

    def send(lead: dict, subject: str, body: str) -> None:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(build(campaign, lead, subject, body))

    return send
