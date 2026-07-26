"""Sends all outbound email via Gmail SMTP.

Credentials come from GMAIL_ADDRESS / GMAIL_APP_PASSWORD environment
variables only — never hardcoded. Deal/confirmation emails go to the
subscriber's own address; operational (tracker down/recovered) emails go to
ADMIN_EMAIL, since those are for the operator, not subscribers.
"""

import os
import smtplib
from datetime import date
from email.message import EmailMessage

from db import Watch
from flights import FareResult

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465


def _send(to_address: str, subject: str, body: str) -> None:
    address = os.environ["GMAIL_ADDRESS"]
    app_password = os.environ["GMAIL_APP_PASSWORD"]

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = address
    msg["To"] = to_address
    msg.set_content(body)

    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) as server:
        server.login(address, app_password)
        server.send_message(msg)


def _format_date_range(depart: date, return_: date) -> str:
    depart_str = f"{depart.strftime('%b')} {depart.day}"
    if depart.month == return_.month and depart.year == return_.year:
        return f"{depart_str}–{return_.day}"
    return f"{depart_str}–{return_.strftime('%b')} {return_.day}"


def _unsubscribe_line(watch: Watch) -> str:
    base_url = os.environ["BASE_URL"]
    return f"\nStop these alerts: {base_url}/unsubscribe/{watch.unsubscribe_token}"


def send_confirmation_email(watch: Watch) -> None:
    base_url = os.environ["BASE_URL"]
    confirm_url = f"{base_url}/confirm/{watch.confirm_token}"
    subject = f"Confirm your flight alert: {watch.origin}→{watch.destination}"
    body = (
        f"Someone (hopefully you) signed up for flight deal alerts:\n\n"
        f"  Route: {watch.origin} -> {watch.destination}\n"
        f"  Target price: ${watch.target_price} roundtrip\n"
        f"  Trip patterns: {', '.join(watch.trip_patterns)}\n\n"
        f"Click to confirm and start receiving alerts:\n{confirm_url}\n\n"
        f"If you didn't request this, ignore this email — nothing happens until "
        f"this link is clicked."
    )
    _send(watch.email, subject, body)


def send_validation_failed_email(email: str, origin: str, destination: str) -> None:
    """Sent when the background route-validation search (see app.py's
    _validate_and_create_watch) finds no flights or errors out - the
    signup's only feedback path, since validation happens after the HTTP
    response has already been sent."""
    subject = f"Couldn't find flights for {origin}→{destination}"
    body = (
        f"We searched {origin} -> {destination} to validate your flight alert "
        f"signup, but couldn't find any flights.\n\n"
        f"Double-check the airport codes are correct (3-letter IATA codes, e.g. "
        f"JFK, LAX, ORD) and try signing up again."
    )
    _send(email, subject, body)


def send_deal_email(watch: Watch, deals: list[FareResult]) -> None:
    """One summary email per watch covering all its deals found this run."""
    if not deals:
        return
    if len(deals) == 1:
        d = deals[0]
        date_range = _format_date_range(date.fromisoformat(d.depart_date), date.fromisoformat(d.return_date))
        subject = f"✈️ DEAL: {d.origin}→{d.destination} ${d.price} roundtrip {date_range}"
    else:
        cheapest = min(deals, key=lambda d: d.price)
        subject = f"✈️ DEAL: {len(deals)} deals found for {watch.origin}→{watch.destination} (cheapest ${cheapest.price})"

    lines = ["Confirm now on Google Flights before booking — fares change by the minute. This is not a locked price.\n"]
    for d in deals:
        date_range = _format_date_range(date.fromisoformat(d.depart_date), date.fromisoformat(d.return_date))
        lines.append(
            f"{d.origin} -> {d.destination}: ${d.price} on {d.airline}\n"
            f"  Dates: {date_range}  ({d.depart_date} to {d.return_date})\n"
            f"  Book: {d.google_flights_url}\n"
        )
    body = "\n".join(lines) + _unsubscribe_line(watch)
    _send(watch.email, subject, body)


def send_tracker_down_email(reasons: list[str]) -> None:
    """Alert the operator that the scraper is presumed broken. reasons: canary/error-rate detail strings."""
    admin = os.environ["ADMIN_EMAIL"]
    subject = "⚠️ TRACKER DOWN: " + "; ".join(reasons)
    body = (
        "The shared flight tracker detected a probable scraper breakage on this run:\n\n"
        + "\n".join(f"- {r}" for r in reasons)
        + "\n\nThis usually means Google changed their markup or is blocking requests. "
        "Check the run logs for details. You'll get one ✅ TRACKER RECOVERED email "
        "once the canary check passes again. No more than one of this email per day."
    )
    _send(admin, subject, body)


def send_tracker_recovered_email() -> None:
    admin = os.environ["ADMIN_EMAIL"]
    _send(admin, "✅ TRACKER RECOVERED", "The canary check passed again — the scraper appears healthy.")
