# Outreach assistant

Turn a CSV of leads into scored contacts, personal email drafts and call scripts. You approve every email before it goes out, and anyone who asks to stop is blocked for good.

It starts in practice mode, which saves emails as files and sends nothing.

## Run it

```bash
pip install -r requirements.txt
uvicorn outreach.app:app
```

Open http://127.0.0.1:8000 and click **Load sample leads**. The sample companies are made up.

To use your own leads, copy `sample_data/campaign.toml`, fill in your details and offer, and set `OUTREACH_CAMPAIGN` to its path. The CSV needs an `email` column. It can also have `name`, `company`, `industry`, `city`, `country`, `phone`, `website` and `timezone`.

## What it does

- **Imports leads** and explains each row it skips: invalid, repeated, no-reply or opted out.
- **Scores leads** from 0 to 100, with a reason for every point.
- **Drafts emails** using only what the lead data says, so there is no invented praise. Two follow-ups are drafted after the first email, and each one needs your approval too.
- **Writes a call script** that says up front it is a sales call.
- **Checks calling hours** in the lead's own time zone: weekdays, 9:00 to 18:00.
- **Handles opt-outs.** A "stop" reply or a do-not-call request blocks both the email address and the phone number, even if the lead is imported again.
- **Limits sending** to a daily maximum across any 24 hours.

## Send real emails

```bash
export OUTREACH_LIVE=yes
export SMTP_HOST=smtp.example.com SMTP_USER=you@example.com SMTP_PASSWORD=your-password
```

Rules for cold email and calls differ by country, and some need consent first. Check the rules where your leads are. The tool adds your postal address and a way to opt out, but it doesn't make a campaign legal.

## Optional: AI opening lines

Set `OPENAI_API_KEY` and `OUTREACH_MODEL` to have a model write the first sentence. `OPENAI_BASE_URL` works for other compatible providers. The model is sent the company, industry, city and country, but not the person's name, email or phone number. If the line is too long, has a link, or the request fails, the standard opening is used.

## Limits

- It doesn't find leads or place calls. You bring the list and make the calls.
- It doesn't read your inbox. Paste each reply into the dashboard so follow-ups stop.
- There is no login, so run it on your own computer only.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover approval, opt-outs, daily limits, follow-ups, calling hours and email header injection.

MIT licence.
