"""Local owner controls and emergency revocation."""

import argparse
import os

from . import vault
from .store import Conflict, Store

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--approve", metavar="DISPLAY_ID")
    actions.add_argument("--revoke-all", action="store_true")
    actions.add_argument("--unlink-feishu", action="store_true")
    actions.add_argument("--backup", metavar="NEW_FILE")
    actions.add_argument("--restore", metavar="BACKUP_FILE")
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(os.environ.get("X_DB", "private/personal.sqlite"))
    try:
        if args.backup:
            print("Messages backed up:", vault.backup(store, args.backup))
        elif args.restore:
            print("Messages restored:", vault.restore(store, args.restore))
        elif args.approve:
            store.approve(args.approve)
            print("Device approved for seven days.")
        elif args.unlink_feishu:
            with store.db() as db:
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='feishu_owner'"
                ).fetchone():
                    db.execute("DELETE FROM feishu_owner")
                    db.execute("DELETE FROM feishu_pending")
                    db.execute("DELETE FROM devices WHERE digest LIKE 'feishu:%'")
                    db.execute("UPDATE policy SET epoch=epoch+1")
            print(
                "Feishu unlinked. Use --revoke-all to revoke existing browser sessions."
            )
        else:
            with store.db() as db:
                db.execute("DELETE FROM devices")
            print("All device sessions revoked.")
    except (ValueError, OSError):
        parser.error("Backup file, key or journal unavailable or invalid.")
    except Conflict as err:
        parser.error(str(err))
