"""Postgres persistence (via Neon): watches, alert_state, health_state.

Multi-tenant equivalent of the personal tracker's sqlite3 db.py. No login
system - a watch's confirm_token/unsubscribe_token pair IS the auth: only the
real inbox owner can click the confirmation link, and only that email's
unsubscribe link can deactivate their own watch.
"""

import contextlib
import os
import secrets
from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row


@dataclass
class Watch:
    id: int
    email: str
    origin: str
    destination: str
    target_price: int
    trip_patterns: list[str]
    confirmed: bool
    confirm_token: str
    unsubscribe_token: str
    active: bool
    created_at: str


@dataclass
class HealthState:
    last_ok_run_at: str | None
    scraper_healthy: bool
    last_health_alert_at: str | None


def _connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def init_db() -> None:
    with contextlib.closing(_connect()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watches (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL,
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                target_price INTEGER NOT NULL,
                trip_patterns TEXT NOT NULL,
                confirmed BOOLEAN NOT NULL DEFAULT FALSE,
                confirm_token TEXT NOT NULL UNIQUE,
                unsubscribe_token TEXT NOT NULL UNIQUE,
                active BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_state (
                watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
                depart_date TEXT NOT NULL,
                return_date TEXT NOT NULL,
                last_alerted_price INTEGER NOT NULL,
                PRIMARY KEY (watch_id, depart_date, return_date)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS health_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_ok_run_at TIMESTAMPTZ,
                scraper_healthy BOOLEAN NOT NULL DEFAULT TRUE,
                last_health_alert_at TIMESTAMPTZ
            )
            """
        )
        conn.execute("INSERT INTO health_state (id, scraper_healthy) VALUES (1, TRUE) ON CONFLICT (id) DO NOTHING")


def _row_to_watch(row: dict) -> Watch:
    return Watch(
        id=row["id"],
        email=row["email"],
        origin=row["origin"],
        destination=row["destination"],
        target_price=row["target_price"],
        trip_patterns=row["trip_patterns"].split(","),
        confirmed=row["confirmed"],
        confirm_token=row["confirm_token"],
        unsubscribe_token=row["unsubscribe_token"],
        active=row["active"],
        created_at=str(row["created_at"]),
    )


def add_watch(email: str, origin: str, destination: str, target_price: int, trip_patterns: list[str]) -> Watch:
    """Inserts an unconfirmed, inactive watch pending an emailed confirm click."""
    confirm_token = secrets.token_urlsafe(24)
    unsubscribe_token = secrets.token_urlsafe(24)
    with contextlib.closing(_connect()) as conn, conn:
        row = conn.execute(
            """
            INSERT INTO watches
                (email, origin, destination, target_price, trip_patterns, confirm_token, unsubscribe_token)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (email, origin, destination, target_price, ",".join(trip_patterns), confirm_token, unsubscribe_token),
        ).fetchone()
    return _row_to_watch(row)


def confirm_watch(token: str) -> Watch | None:
    """Activates the watch matching this confirm_token. Returns it, or None if the token is unknown."""
    with contextlib.closing(_connect()) as conn, conn:
        row = conn.execute(
            "UPDATE watches SET confirmed = TRUE, active = TRUE WHERE confirm_token = %s RETURNING *",
            (token,),
        ).fetchone()
    return _row_to_watch(row) if row else None


def unsubscribe_watch(token: str) -> Watch | None:
    """Deactivates the watch matching this unsubscribe_token. Returns it, or None if the token is unknown."""
    with contextlib.closing(_connect()) as conn, conn:
        row = conn.execute(
            "UPDATE watches SET active = FALSE WHERE unsubscribe_token = %s RETURNING *",
            (token,),
        ).fetchone()
    return _row_to_watch(row) if row else None


def get_active_watches() -> list[Watch]:
    with contextlib.closing(_connect()) as conn, conn:
        rows = conn.execute("SELECT * FROM watches WHERE confirmed AND active").fetchall()
    return [_row_to_watch(row) for row in rows]


def get_last_alerted_price(watch_id: int, depart_date: str, return_date: str) -> int | None:
    with contextlib.closing(_connect()) as conn, conn:
        row = conn.execute(
            "SELECT last_alerted_price FROM alert_state WHERE watch_id = %s AND depart_date = %s AND return_date = %s",
            (watch_id, depart_date, return_date),
        ).fetchone()
    return row["last_alerted_price"] if row else None


def record_alert(watch_id: int, depart_date: str, return_date: str, price: int) -> None:
    with contextlib.closing(_connect()) as conn, conn:
        conn.execute(
            """
            INSERT INTO alert_state (watch_id, depart_date, return_date, last_alerted_price)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (watch_id, depart_date, return_date)
            DO UPDATE SET last_alerted_price = excluded.last_alerted_price
            """,
            (watch_id, depart_date, return_date, price),
        )


def get_health_state() -> HealthState:
    with contextlib.closing(_connect()) as conn, conn:
        row = conn.execute("SELECT * FROM health_state WHERE id = 1").fetchone()
    return HealthState(
        last_ok_run_at=str(row["last_ok_run_at"]) if row["last_ok_run_at"] else None,
        scraper_healthy=row["scraper_healthy"],
        last_health_alert_at=str(row["last_health_alert_at"]) if row["last_health_alert_at"] else None,
    )


def set_scraper_healthy(healthy: bool) -> None:
    with contextlib.closing(_connect()) as conn, conn:
        conn.execute("UPDATE health_state SET scraper_healthy = %s WHERE id = 1", (healthy,))


def set_last_ok_run_at(timestamp: str) -> None:
    with contextlib.closing(_connect()) as conn, conn:
        conn.execute("UPDATE health_state SET last_ok_run_at = %s WHERE id = 1", (timestamp,))


def set_last_health_alert_at(timestamp: str) -> None:
    with contextlib.closing(_connect()) as conn, conn:
        conn.execute("UPDATE health_state SET last_health_alert_at = %s WHERE id = 1", (timestamp,))
