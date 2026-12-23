"""Local terminal only. No remote route grants approval."""

import argparse
import os

from .store import Conflict, Store

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--approve", metavar="DISPLAY_ID")
    actions.add_argument("--revoke-all", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(os.environ.get("X_DB", "private/personal.sqlite"))
    try:
        if args.approve:
            store.approve(args.approve)
            print("Device approved for seven days.")
        else:
            with store.db() as db:
                db.execute("DELETE FROM devices")
            print("All device sessions revoked.")
    except Conflict as err:
        parser.error(str(err))
