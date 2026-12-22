"""Dashboard. Run with: uvicorn outreach.app:app"""

import os
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import campaign as flow
from . import config
from .compose import call_script
from .leads import import_csv
from .mailer import by_smtp, to_folder
from .store import Store

ROOT = Path(__file__).parent.parent
settings = config.load(os.environ.get("OUTREACH_CAMPAIGN", ROOT / "sample_data" / "campaign.toml"))
store = Store(os.environ.get("OUTREACH_DB", "outreach.db"))
live = os.environ.get("OUTREACH_LIVE") == "yes"
lock = Lock()
app = FastAPI(title="Outreach assistant")


class Call(BaseModel):
    outcome: str
    notes: str = ""


class Reply(BaseModel):
    text: str


def load_lines(lines: list[str]) -> dict:
    try:
        with lock:
            result = import_csv(lines, store, settings)
            return {"added": result.added, "skipped": result.skipped, "drafted": flow.draft(store, settings)}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.exception_handler(LookupError)
def missing(_, error: LookupError):
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": str(error)}, status_code=404)


@app.get("/")
def home() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/state")
def state() -> dict:
    with lock:
        leads = store.rows("SELECT * FROM leads ORDER BY score DESC, id")
        for lead in leads:
            lead["can_call"], lead["call_note"] = flow.can_call(lead)
        return {"live": live, "limit": settings.daily_limit, "leads": leads}


@app.get("/api/leads/{lead_id}")
def lead_detail(lead_id: int) -> dict:
    with lock:
        lead = store.lead(lead_id)
        return {
            "script": call_script(lead, settings),
            "emails": store.rows("SELECT * FROM emails WHERE lead_id = ? ORDER BY step", lead_id),
            "calls": store.rows("SELECT * FROM calls WHERE lead_id = ? ORDER BY id DESC", lead_id),
        }


@app.post("/api/import")
def upload(file: UploadFile) -> dict:
    return load_lines(file.file.read(5_000_000).decode("utf-8-sig", errors="replace").splitlines(keepends=True))


@app.post("/api/samples")
def samples() -> dict:
    return load_lines((ROOT / "sample_data" / "leads.csv").read_text().splitlines(keepends=True))


@app.post("/api/emails/{email_id}/approve", status_code=204)
def approve(email_id: int) -> None:
    with lock:
        if not flow.approve(store, email_id):
            raise HTTPException(409, "This email is no longer a draft")


@app.post("/api/send")
def send() -> dict:
    with lock:
        return flow.send_due(store, settings, by_smtp(settings) if live else to_folder(settings, "outbox"))


@app.post("/api/leads/{lead_id}/call", status_code=204)
def call(lead_id: int, body: Call) -> None:
    try:
        with lock:
            flow.record_call(store, lead_id, body.outcome, body.notes)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/leads/{lead_id}/reply")
def reply(lead_id: int, body: Reply) -> dict:
    with lock:
        store.lead(lead_id)
        return {"status": flow.record_reply(store, lead_id, body.text)}
