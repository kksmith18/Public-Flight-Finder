"""One-off local dev helper: inserts a confirmed, active test watch directly
(bypassing the email confirm flow) so scan.py can be exercised without going
through the web app first. Not used in production.
"""

import sys

from dotenv import load_dotenv

load_dotenv()

import db


def main() -> None:
    if len(sys.argv) != 5:
        print("Usage: python dev_seed.py EMAIL ORIGIN DEST TARGET_PRICE")
        sys.exit(1)

    email, origin, destination, target_price = sys.argv[1:5]
    db.init_db()
    watch = db.add_watch(email, origin.upper(), destination.upper(), int(target_price), ["fri_mon"])
    confirmed = db.confirm_watch(watch.confirm_token)
    print(f"Seeded confirmed watch #{confirmed.id}: {confirmed.origin} -> {confirmed.destination}, target ${confirmed.target_price}")


if __name__ == "__main__":
    main()
