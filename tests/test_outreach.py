from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from outreach import campaign as flow
from outreach import config
from outreach.compose import call_script, email
from outreach.leads import import_csv
from outreach.mailer import build, to_folder
from outreach.store import Store

SAMPLES = Path(__file__).parent.parent / "sample_data"
SETTINGS = config.load(SAMPLES / "campaign.toml")
MONDAY = datetime(2026, 12, 21, 10, tzinfo=UTC)


@pytest.fixture
def store():
    s = Store(":memory:")
    import_csv((SAMPLES / "leads.csv").read_text().splitlines(), s, SETTINGS)
    return s


def approve_all(store):
    for row in store.rows("SELECT id FROM emails WHERE status = 'draft'"):
        flow.approve(store, row["id"])


def collector():
    sent = []
    return sent, lambda lead, subject, body: sent.append((lead["email"], subject, body))


def test_import_skips_bad_and_repeated_rows(store):
    assert len(store.rows("SELECT * FROM leads")) == 5
    result = import_csv(["email,company\n", "PRIYA@harbourimports.example,Again\n", "bad,Bad\n"], store, SETTINGS)
    assert result.added == 0 and len(result.skipped) == 2


def test_import_needs_an_email_column(store):
    with pytest.raises(ValueError):
        import_csv(["name\n", "Sam\n"], store, SETTINGS)


def test_scores_have_reasons(store):
    priya = store.lead(1)
    assert priya["score"] == 100 and "target industry +40" in priya["reasons"]
    assert store.rows("SELECT score FROM leads WHERE company = 'Cork Bakery'")[0]["score"] < 50


def test_nothing_is_sent_without_approval(store):
    assert flow.draft(store, SETTINGS) == 4
    sent, sender = collector()
    assert flow.send_due(store, SETTINGS, sender)["sent"] == 0 and not sent


def test_every_email_says_who_sent_it_and_how_to_stop(store):
    for step in range(3):
        _, body = email(store.lead(1), SETTINGS, step)
        assert SETTINGS.postal_address in body and "Reply STOP" in body and "{" not in body


def test_missing_details_do_not_leave_gaps(store):
    lead = store.lead(1) | {"name": "", "company": "", "industry": "", "city": "", "country": ""}
    _, body = email(lead, SETTINGS, 0)
    assert "Hi there," in body and "  " not in body and " ." not in body


def test_follow_ups_are_drafted_then_end(store):
    flow.draft(store, SETTINGS)
    sent, sender = collector()
    at = MONDAY + timedelta(days=30)
    for _ in range(5):
        approve_all(store)
        flow.send_due(store, SETTINGS, sender, at)
        at += timedelta(days=10)
    assert len([s for s in sent if s[0].startswith("priya")]) == 3


def test_daily_limit(store):
    small = config.Campaign(**{**SETTINGS.__dict__, "daily_limit": 2})
    flow.draft(store, small)
    approve_all(store)
    _, sender = collector()
    at = datetime.now(UTC) + timedelta(minutes=1)
    assert flow.send_due(store, small, sender, at)["sent"] == 2
    assert flow.send_due(store, small, sender, at + timedelta(hours=1))["sent"] == 0
    assert flow.send_due(store, small, sender, at + timedelta(hours=25))["sent"] == 2


@pytest.mark.parametrize("text", ["STOP", "stop please", "Unsubscribe", "Please remove me from this"])
def test_stop_blocks_the_contact_for_good(store, text):
    flow.draft(store, SETTINGS)
    approve_all(store)
    assert flow.record_reply(store, 1, text) == "opted_out"
    sent, sender = collector()
    flow.send_due(store, SETTINGS, sender)
    assert "priya@harbourimports.example" not in [s[0] for s in sent]
    store.run("DELETE FROM emails WHERE lead_id = 1")
    store.run("DELETE FROM leads WHERE id = 1")
    again = import_csv(["email\n", "priya@harbourimports.example\n"], store, SETTINGS)
    assert "opted out" in again.skipped[0]


def test_a_normal_reply_stops_follow_ups_only(store):
    flow.draft(store, SETTINGS)
    assert flow.record_reply(store, 1, "We can't stop thinking about it, tell me more") == "replied"
    assert not store.opted_out(store.lead(1))
    assert store.rows("SELECT status FROM emails WHERE lead_id = 1")[0]["status"] == "cancelled"


def test_failed_send_is_recorded(store):
    flow.draft(store, SETTINGS)
    approve_all(store)

    def broken(*_):
        raise ConnectionError

    assert flow.send_due(store, SETTINGS, broken)["failed"] == 4


def test_calling_hours_use_the_lead_time_zone(store):
    london = store.rows("SELECT * FROM leads WHERE city = 'Liverpool'")[0]
    assert flow.can_call(london, MONDAY)[0]
    assert not flow.can_call(store.lead(1), MONDAY)[0]  # 20:00 in Brisbane
    assert not flow.can_call(london, MONDAY - timedelta(days=1))[0]  # Sunday
    assert flow.can_call(london | {"timezone": ""}, MONDAY) == (False, "Time zone missing")


def test_do_not_call_also_stops_emails(store):
    flow.draft(store, SETTINGS)
    flow.record_call(store, 1, "do_not_call")
    assert store.lead(1)["status"] == "opted_out"
    with pytest.raises(ValueError):
        flow.record_call(store, 2, "maybe")


def test_call_script_is_open_about_being_a_sales_call(store):
    assert any("sales call" in part["say"] for part in call_script(store.lead(1), SETTINGS))


def test_headers_cannot_be_injected(store):
    message = build(SETTINGS, store.lead(1), "Hello\r\nBcc: other@example.com", "Hi")
    assert message["Bcc"] is None and message["List-Unsubscribe"]


def test_practice_mode_writes_files(store, tmp_path):
    to_folder(SETTINGS, tmp_path)(store.lead(1), "Hi", "Body")
    assert len(list(tmp_path.glob("*.eml"))) == 1


def test_web_flow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from outreach import app as web

    monkeypatch.setattr(web, "store", Store(":memory:"))
    client = TestClient(web.app)
    assert client.get("/").status_code == 200
    assert client.post("/api/samples").json()["added"] == 5
    detail = client.get("/api/leads/1").json()
    email_id = detail["emails"][0]["id"]
    assert client.post(f"/api/emails/{email_id}/approve").status_code == 204
    assert client.post(f"/api/emails/{email_id}/approve").status_code == 409
    assert client.post("/api/send").json() == {"sent": 1, "failed": 0, "blocked": 0}
    assert client.get("/api/leads/99").status_code == 404
    assert client.post("/api/leads/1/reply", json={"text": "stop"}).json() == {"status": "opted_out"}
    assert client.post("/api/import", files={"file": ("a.csv", b"name\nx\n")}).status_code == 422
