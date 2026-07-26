"""Daily scan loop for the shared multi-user tracker. Meant to run via a
GitHub Actions cron job. Unlike the personal tracker, deal emails go to each
watch's own subscriber, not one self-addressed inbox.
"""

import random
import time
from datetime import date

from dotenv import load_dotenv

load_dotenv()

import db
import health
from dates import fri_mon_pairs, fri_sun_pairs, sat_sun_pairs, thu_mon_pairs, thu_sun_pairs, week_pairs
from emailer import send_deal_email
from flights import get_cheapest_fare

PATTERN_GENERATORS = {
    "fri_mon": fri_mon_pairs,
    "thu_mon": thu_mon_pairs,
    "thu_sun": thu_sun_pairs,
    "fri_sun": fri_sun_pairs,
    "sat_sun": sat_sun_pairs,
    "week": week_pairs,
}

# Once results go empty/failed this many weeks in a row for a pattern, assume
# we've walked past the booking horizon for that route and stop querying
# further-out dates.
BOOKING_HORIZON_STREAK = 2

# Warn in logs if a run's planned query volume creeps past this.
QUERY_VOLUME_WARN_THRESHOLD = 500


def scan_watch(watch: db.Watch, today: date) -> tuple[list, int, int, int]:
    """Scan one watch across its patterns.

    Returns (deals, attempted, failures, successes). deals is a list of
    FareResult objects that are at/under target AND a new low vs.
    alert_state. successes counts queries that returned >=1 flight, used by
    the health error-rate check.
    """
    deals = []
    attempted = 0
    failures = 0
    successes = 0

    for pattern in watch.trip_patterns:
        generator = PATTERN_GENERATORS.get(pattern)
        if generator is None:
            print(f"  pattern '{pattern}' unknown, skipping")
            continue

        pairs = generator(today)
        consecutive_empty = 0
        for i, (depart, ret) in enumerate(pairs):
            attempted += 1
            depart_s, ret_s = depart.isoformat(), ret.isoformat()
            try:
                fare = get_cheapest_fare(watch.origin, watch.destination, depart_s, ret_s)
            except Exception as exc:
                failures += 1
                consecutive_empty += 1
                print(f"  {depart} -> {ret}: QUERY FAILED ({exc})")
            else:
                if fare is None:
                    consecutive_empty += 1
                    print(f"  {depart} -> {ret}: no flights found")
                else:
                    successes += 1
                    consecutive_empty = 0
                    note = ""
                    if fare.price <= watch.target_price:
                        last_price = db.get_last_alerted_price(watch.id, depart_s, ret_s)
                        if last_price is None or fare.price < last_price:
                            deals.append(fare)
                            note = " <-- NEW LOW, alerting"
                        else:
                            note = f" <-- under target but already alerted at ${last_price}"
                    print(f"  {depart} -> {ret}: ${fare.price} on {fare.airline}{note}")

            if consecutive_empty >= BOOKING_HORIZON_STREAK:
                print(f"  Stopping '{pattern}' early: {consecutive_empty} consecutive empty/failed results.")
                break

            if i < len(pairs) - 1:
                time.sleep(random.uniform(1, 3))

    return deals, attempted, failures, successes


def run_scan() -> None:
    db.init_db()
    today = date.today()

    canary_ok, canary_detail = health.run_canary_check(today)
    print(f"Canary check ({health.CANARY_ORIGIN}->{health.CANARY_DESTINATION}): {canary_detail}\n")

    watches = db.get_active_watches()
    print(f"Scanning {len(watches)} active watch(es)\n")

    planned_queries = sum(
        len(PATTERN_GENERATORS[p](today)) for w in watches for p in w.trip_patterns if p in PATTERN_GENERATORS
    )
    if planned_queries > QUERY_VOLUME_WARN_THRESHOLD:
        print(
            f"WARNING: this run is planned for {planned_queries} queries, over the "
            f"{QUERY_VOLUME_WARN_THRESHOLD} soft ceiling. Consider trimming watches/patterns.\n"
        )

    total_attempted = 0
    total_failures = 0
    total_successes = 0
    total_deals = 0

    for watch in watches:
        print(f"#{watch.id} {watch.email}: {watch.origin} -> {watch.destination}, target ${watch.target_price}, patterns={watch.trip_patterns}")
        deals, attempted, failures, successes = scan_watch(watch, today)
        total_attempted += attempted
        total_failures += failures
        total_successes += successes
        print()

        if deals:
            send_deal_email(watch, deals)
            for fare in deals:
                db.record_alert(watch.id, fare.depart_date, fare.return_date, fare.price)
            total_deals += len(deals)
            print(f"  Sent deal email to {watch.email} for {len(deals)} deal(s); alert_state updated.\n")

    print(f"{total_attempted} queries attempted, {total_failures} failed, {total_deals} new-low deal(s) sent")

    unhealthy, reasons = health.is_unhealthy(canary_ok, total_attempted, total_successes)
    health.handle_health_result(unhealthy, reasons, canary_detail)

    if unhealthy:
        print(f"Run flagged UNHEALTHY: {reasons}. Skipping Healthchecks ping.")
    else:
        print("Run healthy.")
        health.ping_healthcheck()


if __name__ == "__main__":
    run_scan()
