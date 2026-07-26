"""One-off local test of the signup -> confirm -> unsubscribe flow. Not used
in production; exercises app.py's routes via Flask's test client.
"""

from dotenv import load_dotenv

load_dotenv()

import app as app_module
import db

client = app_module.app.test_client()

print("--- GET / ---")
r = client.get("/")
print(r.status_code, "ok" if b"Flight Deal Alerts" in r.data else "MISSING EXPECTED TEXT")

print("\n--- POST /signup (valid) ---")
r = client.post(
    "/signup",
    data={
        "origin": "jfk",
        "destination": "roc",
        "target_price": "120",
        "pattern_fri_mon": "on",
        "email": "kylescheapflighttracker@gmail.com",
        "website": "",
    },
)
print(r.status_code, "ok" if b"Check your email" in r.data else r.data[:300])

with db._connect() as conn:
    row = conn.execute(
        "SELECT * FROM watches WHERE email = %s ORDER BY id DESC LIMIT 1", ("kylescheapflighttracker@gmail.com",)
    ).fetchone()
watch = db._row_to_watch(row)
print(f"watch #{watch.id}: confirmed={watch.confirmed} active={watch.active}")

print("\n--- POST /signup (bad IATA) ---")
r = client.post(
    "/signup",
    data={"origin": "X", "destination": "ROC", "target_price": "100", "pattern_fri_mon": "on", "email": "a@b.com", "website": ""},
)
print(r.status_code, "ok (rejected)" if b"3-letter airport codes" in r.data else "UNEXPECTED")

print("\n--- POST /signup (honeypot filled) ---")
r = client.post(
    "/signup",
    data={
        "origin": "JFK",
        "destination": "ROC",
        "target_price": "100",
        "pattern_fri_mon": "on",
        "email": "bot@example.com",
        "website": "http://spam.example",
    },
)
print(r.status_code, "ok (silently accepted, no watch)" if b"Check your email" in r.data else "UNEXPECTED")
with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE email = %s", ("bot@example.com",)).fetchone()
print("bot watch created:", row is not None, "(should be False)")

print("\n--- GET /confirm/<token> ---")
r = client.get(f"/confirm/{watch.confirm_token}")
print(r.status_code, "ok" if b"You're all set" in r.data else r.data[:300])

with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE id = %s", (watch.id,)).fetchone()
w2 = db._row_to_watch(row)
print(f"after confirm: confirmed={w2.confirmed} active={w2.active}")

print("\n--- GET /confirm/<bad-token> ---")
r = client.get("/confirm/not-a-real-token")
print(r.status_code, "ok (404)" if r.status_code == 404 else "UNEXPECTED")

print("\n--- GET /unsubscribe/<token> ---")
r = client.get(f"/unsubscribe/{w2.unsubscribe_token}")
print(r.status_code, "ok" if b"Unsubscribed" in r.data else r.data[:300])

with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE id = %s", (watch.id,)).fetchone()
w3 = db._row_to_watch(row)
print(f"after unsubscribe: confirmed={w3.confirmed} active={w3.active}")

print("\n--- cleanup ---")
with db._connect() as conn, conn:
    conn.execute("DELETE FROM watches WHERE email IN (%s, %s)", ("kylescheapflighttracker@gmail.com", "bot@example.com"))
print("test watches removed")
