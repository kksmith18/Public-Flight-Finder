# Public Flight Tracker

A shared, multi-user flight price tracker. Anyone can sign up with an email,
an origin/destination, a target price, and which trip-length patterns they
care about (long weekend, full week, etc.) — they get emailed automatically
when a matching roundtrip fare drops to their target.

This is the multi-user sibling of the personal "Cheap Flight Tracker" project
(a separate, untouched repo). Core flight-search and date-pattern logic
(`flights.py`, `dates.py`) is copied from there, not shared as a dependency,
so the two projects stay fully decoupled.

## Architecture

- **Web app** (`app.py`, Flask) — the signup form, plus `/confirm/<token>`
  and `/unsubscribe/<token>`. Deployed to Render as an always-on web service.
- **Database** (Postgres, hosted on Neon) — shared by the web app and the
  scan job. No login system: each watch carries its own `confirm_token`
  (activates it) and `unsubscribe_token` (deactivates it) — a lightweight
  double opt-in, not a full auth system.
- **Scan job** (`scan.py`) — runs daily via GitHub Actions cron, same shape
  as the personal tracker's scan loop. Scans every confirmed+active watch,
  emails deals to each subscriber's own address (not batched across users),
  and includes an unsubscribe link in every deal email.
- **Health monitoring** (`health.py`) — same canary (JFK→SFO) + error-rate
  checks as the personal tracker, but `⚠️ TRACKER DOWN` / `✅ RECOVERED`
  emails go to `ADMIN_EMAIL` (the operator), not subscribers. A separate
  Healthchecks.io ping (its own check, distinct from the personal tracker's)
  catches the job not running at all.

## Anti-spoofing

Signing up never activates a watch immediately. A confirmation email is sent
to the submitted address, and the watch stays inert until that link is
clicked — so nobody can sign up an email address that isn't theirs.

## Setup

### 1. Neon (database)

Sign up at https://neon.tech, create a project, and grab the connection
string from the dashboard — looks like
`postgresql://user:password@host/dbname?sslmode=require`.

### 2. Gmail (sending)

Use a **dedicated** Gmail account for this (not your personal one) — deal
emails go to other people, so keeping it separate protects your personal
account's sending reputation if anything ever gets flagged. Enable 2-Step
Verification, then generate an App Password:
https://myaccount.google.com/apppasswords

### 3. Healthchecks.io

Can live under your existing Healthchecks.io login — just add a **new
Project** there (e.g. "Public Flight Tracker") so its check and email
integration stay separate from any other tracker. Inside that project: add
an Email integration pointing at wherever you want operational alerts to
land, then create a daily check (~1 hour grace) and grab its ping URL.

### 4. Local `.env`

Copy `.env.example` to `.env` and fill in `GMAIL_ADDRESS`,
`GMAIL_APP_PASSWORD`, `ADMIN_EMAIL`, `DATABASE_URL`, `HEALTHCHECK_URL`. Keep
`BASE_URL=http://localhost:5000` for local runs — it's used to build the
confirm/unsubscribe links in emails.

### 5. Render (web app hosting)

Create a free Web Service on https://render.com pointed at this repo:
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app --bind 0.0.0.0:$PORT` (Render assigns a
  dynamic port via `$PORT` — without the explicit bind, the app starts but
  Render can't route to it, and every request 404s with `x-render-routing:
  no-server`)
- Environment variables: same as `.env`, except `BASE_URL` should be the
  live Render URL (e.g. `https://your-app.onrender.com`)

### 6. GitHub Actions (daily scan)

Repo secrets needed: `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `ADMIN_EMAIL`,
`DATABASE_URL`, `HEALTHCHECK_URL`. No `BASE_URL` secret needed for the scan
job specifically — but deal emails need it to build unsubscribe links, so add
it there too, set to the live Render URL.

## Local development

```
pip install -r requirements.txt
python app.py          # signup form at http://localhost:5000
python scan.py          # run one scan manually
python dev_seed.py you@example.com JFK ROC 150   # seed a confirmed test watch, skipping the email step
```

## Known caveats

Same as the personal tracker: Southwest never appears on Google Flights,
"separate tickets booked together" split-fares aren't captured, and prices
are a live snapshot, not a locked price. GitHub also auto-disables scheduled
Actions workflows after ~60 days of repo inactivity — push any commit to
reset the clock; the Healthchecks ping is what catches this if it happens.
