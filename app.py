"""Signup web app: a form to create flight-deal watches, plus confirm/
unsubscribe links. Deployed to Render; the daily scan itself runs separately
via a GitHub Actions cron (scan.py), not from this process.
"""

import re
import threading
from datetime import date, timedelta

from dotenv import load_dotenv

load_dotenv()

from flask import Flask, render_template, request

import db
from emailer import send_confirmation_email, send_validation_failed_email
from flights import get_cheapest_fare
from scan import PATTERN_GENERATORS

app = Flask(__name__)
db.init_db()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

PATTERN_LABELS = {
    "fri_mon": "Fri → Mon (weekend, 3 nights)",
    "thu_mon": "Thu → Mon (long weekend, 4 nights)",
    "thu_sun": "Thu → Sun (3 nights)",
    "fri_sun": "Fri → Sun (2 nights)",
    "sat_sun": "Sat → Sun (1 night)",
    "week": "Full week (7 nights)",
}


def _is_iata_code(code: str) -> bool:
    return len(code) == 3 and code.isalpha()


def _near_term_dates() -> tuple[str, str]:
    depart = date.today() + timedelta(days=14)
    ret = depart + timedelta(days=3)
    return depart.isoformat(), ret.isoformat()


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", patterns=PATTERN_LABELS, error=None, form={})


def _validate_and_create_watch(email: str, origin: str, destination: str, target_price: int, patterns: list[str]) -> None:
    """Runs in a background thread (see signup() below): the live route-validation
    search can take longer than Render's ~30s request timeout, so it must not
    block the HTTP response. Emails the outcome either way once it's done.
    """
    try:
        fare = get_cheapest_fare(origin, destination, *_near_term_dates())
    except Exception:
        fare = None
    if fare is None:
        send_validation_failed_email(email, origin, destination)
        return

    watch = db.add_watch(email, origin, destination, target_price, patterns)
    send_confirmation_email(watch)


@app.route("/signup", methods=["POST"])
def signup():
    form = request.form

    # Honeypot: real users never fill this hidden field. Silently "succeed"
    # for bots instead of revealing the trap.
    if form.get("website"):
        return render_template("confirm_sent.html", email="")

    origin = form.get("origin", "").strip().upper()
    destination = form.get("destination", "").strip().upper()
    email = form.get("email", "").strip()
    patterns = [p for p in PATTERN_LABELS if form.get(f"pattern_{p}")]

    def error(msg):
        return render_template("index.html", patterns=PATTERN_LABELS, error=msg, form=form)

    if not _is_iata_code(origin) or not _is_iata_code(destination):
        return error("Origin and destination must be 3-letter airport codes (e.g. JFK).")
    if not patterns:
        return error("Pick at least one trip pattern.")
    if not EMAIL_RE.match(email):
        return error("Enter a valid email address.")
    try:
        target_price = int(form.get("target_price", ""))
        if target_price <= 0:
            raise ValueError
    except ValueError:
        return error("Target price must be a positive whole number.")

    # The live route-validation search runs after we've already responded -
    # see _validate_and_create_watch's docstring for why.
    threading.Thread(
        target=_validate_and_create_watch,
        args=(email, origin, destination, target_price, patterns),
        daemon=True,
    ).start()
    return render_template("confirm_sent.html", email=email)


@app.route("/confirm/<token>")
def confirm(token):
    watch = db.confirm_watch(token)
    if watch is None:
        return render_template("token_invalid.html"), 404
    return render_template("confirmed.html", watch=watch)


@app.route("/unsubscribe/<token>")
def unsubscribe(token):
    watch = db.unsubscribe_watch(token)
    if watch is None:
        return render_template("token_invalid.html"), 404
    return render_template("unsubscribed.html", watch=watch)


if __name__ == "__main__":
    app.run(debug=True)
