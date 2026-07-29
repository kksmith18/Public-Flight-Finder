"""One-off local test of the signup -> confirm -> unsubscribe flow. Not used
in production; exercises app.py's routes via Flask's test client.

Signup's route-validation now runs in a background thread (see app.py's
_validate_and_create_watch) so the HTTP response doesn't block on it - this
test polls the DB briefly afterward instead of expecting the watch to exist
immediately.
"""

import time

from dotenv import load_dotenv

load_dotenv()

import app as app_module
import db

client = app_module.app.test_client()


def max_watch_id():
    with db._connect() as conn:
        row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM watches").fetchone()
    return row["m"]


def wait_for_watch(email, since_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM watches WHERE email = %s AND id > %s ORDER BY id DESC LIMIT 1", (email, since_id)
            ).fetchone()
        if row:
            return db._row_to_watch(row)
        time.sleep(1)
    return None


print("--- GET / ---")
r = client.get("/")
print(r.status_code, "ok" if b"Flight Deal Alerts" in r.data else "MISSING EXPECTED TEXT")

print("\n--- POST /signup (valid) ---")
since_id = max_watch_id()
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
print(r.status_code, "ok" if b"SEARCHING" in r.data else r.data[:300])

watch = wait_for_watch("kylescheapflighttracker@gmail.com", since_id)
if watch is None:
    print("FAILED: watch never appeared within timeout")
else:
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
print(r.status_code, "ok (silently accepted, no watch)" if b"Almost there" in r.data else "UNEXPECTED")
time.sleep(2)
with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE email = %s", ("bot@example.com",)).fetchone()
print("bot watch created:", row is not None, "(should be False)")

print("\n--- GET /confirm/<token> ---")
r = client.get(f"/confirm/{watch.confirm_token}")
print(r.status_code, "ok" if b"CONFIRMED" in r.data else r.data[:300])

with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE id = %s", (watch.id,)).fetchone()
w2 = db._row_to_watch(row)
print(f"after confirm: confirmed={w2.confirmed} active={w2.active}")

print("\n--- GET /confirm/<bad-token> ---")
r = client.get("/confirm/not-a-real-token")
print(r.status_code, "ok (404)" if r.status_code == 404 else "UNEXPECTED")

print("\n--- GET /unsubscribe/<token> ---")
r = client.get(f"/unsubscribe/{w2.unsubscribe_token}")
print(r.status_code, "ok" if b"STOPPED" in r.data else r.data[:300])

with db._connect() as conn:
    row = conn.execute("SELECT * FROM watches WHERE id = %s", (watch.id,)).fetchone()
w3 = db._row_to_watch(row)
print(f"after unsubscribe: confirmed={w3.confirmed} active={w3.active}")

print("\n--- cleanup ---")
with db._connect() as conn, conn:
    conn.execute("DELETE FROM watches WHERE email IN (%s, %s)", ("kylescheapflighttracker@gmail.com", "bot@example.com"))
print("test watches removed")
