"""Manage invites and users of a public deployment. Uses the same database as the server (CODEVIZ_DB).

    python -m backend.admin invite create --uses 30 --label "CS101 group A" --days 14
    python -m backend.admin invite list
    python -m backend.admin invite revoke 3
    python -m backend.admin user list
    python -m backend.admin user disable 12        (signs them out at once)
    python -m backend.admin user enable 12
    python -m backend.admin user delete 12         (account and run log, for good: a deletion request)
    python -m backend.admin activity --days 1      (who ran how much: spot abuse)
    python -m backend.admin audit                  (what admins changed, newest first)
    python -m backend.admin backup /data/backups --keep 14 [--every-hours 24 --prune-days 90]
    python -m backend.admin restore /data/backups/codeviz-20260101-000000.db --yes   (stop the server first)

An invite code is printed once when it is created; only its hash is stored. Every change made here is written to the
audit log with --as NAME (default: $CODEVIZ_ADMIN, $SUDO_USER or $USER).
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.db import Store  # noqa: E402


def when(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "-"


def default_actor():
    return os.environ.get("CODEVIZ_ADMIN") or os.environ.get("SUDO_USER") or os.environ.get("USER") or "admin"


def run_backups(store, folder, keep, every_hours, prune_days, out):
    """One backup (and run-log pruning), or forever every N hours when every_hours is set (the compose service)."""
    while True:
        try:
            path = store.backup(folder, keep)
            (Path(folder) / ".last-ok").touch()   # the backup container's health check reads this
            removed = store.prune_runs(time.time() - prune_days * 86400) if prune_days else 0
            print(json.dumps({"event": "backup", "file": str(path), "bytes": path.stat().st_size,
                              "kept": keep, "run_log_pruned": removed}), file=out, flush=True)
        except Exception as exc:   # keep the service alive; the next round may succeed
            print(json.dumps({"event": "backup_failed", "error": f"{type(exc).__name__}: {exc}"}), file=out, flush=True)
            if not every_hours:
                return 1
        if not every_hours:
            return 0
        time.sleep(every_hours * 3600)


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(prog="python -m backend.admin", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=os.environ.get("CODEVIZ_DB") or str(ROOT / "data" / "codeviz.db"))
    parser.add_argument("--as", dest="actor", default=default_actor(), help="your name, for the audit log")
    sub = parser.add_subparsers(dest="what", required=True)
    inv = sub.add_parser("invite").add_subparsers(dest="action", required=True)
    create = inv.add_parser("create")
    create.add_argument("--uses", type=int, default=1, help="how many people can sign up with it (default 1)")
    create.add_argument("--label", default="", help="a note for you, e.g. the class")
    create.add_argument("--days", type=float, default=None, help="expires after this many days (default: never)")
    inv.add_parser("list")
    inv.add_parser("revoke").add_argument("id", type=int)
    usr = sub.add_parser("user").add_subparsers(dest="action", required=True)
    usr.add_parser("list")
    for name in ("disable", "enable", "delete"):
        usr.add_parser(name).add_argument("id", type=int)
    act = sub.add_parser("activity")
    act.add_argument("--days", type=float, default=1)
    aud = sub.add_parser("audit")
    aud.add_argument("--limit", type=int, default=50)
    bak = sub.add_parser("backup")
    bak.add_argument("folder")
    bak.add_argument("--keep", type=int, default=14, help="newest backups to keep (default 14)")
    bak.add_argument("--every-hours", type=float, default=None, help="repeat forever with this interval")
    bak.add_argument("--prune-days", type=float, default=None, help="also delete run log entries older than this")
    res = sub.add_parser("restore")
    res.add_argument("file")
    res.add_argument("--yes", action="store_true", help="really replace the current database")
    args = parser.parse_args(argv)
    store = Store(args.db)
    audit = lambda action, target="", detail="": store.log_action(args.actor, action, target, detail)  # noqa: E731

    if args.what == "invite" and args.action == "create":
        invite_id, code = store.create_invite(args.uses, args.label, args.days)
        audit("invite.create", invite_id, json.dumps({"uses": args.uses, "label": args.label, "days": args.days}))
        print(f"Invite {invite_id} ({args.uses} seat{'s' if args.uses != 1 else ''}"
              f"{f', expires in {args.days:g} days' if args.days else ''}). Share this code; it is not shown again:", file=out)
        print(code, file=out)
    elif args.what == "invite" and args.action == "list":
        print(f"{'id':>4}  {'seats left':>10}  {'used':>4}  {'expires':16}  {'state':8}  label", file=out)
        for i in store.list_invites():
            print(f"{i['id']:>4}  {i['uses_left']:>10}  {i['used']:>4}  {when(i['expires_at']):16}  "
                  f"{'revoked' if i['revoked'] else 'active':8}  {i['label']}", file=out)
    elif args.what == "invite" and args.action == "revoke":
        ok = store.revoke_invite(args.id)
        if ok:
            audit("invite.revoke", args.id)
        print("Revoked." if ok else "No such invite.", file=out)
        return 0 if ok else 1
    elif args.what == "user" and args.action == "list":
        print(f"{'id':>4}  {'invite':>6}  {'runs':>6}  {'joined':16}  state", file=out)
        for u in store.list_users():
            print(f"{u['id']:>4}  {u['invite_id'] or '-':>6}  {u['runs']:>6}  {when(u['created_at']):16}  "
                  f"{'disabled' if u['disabled'] else 'active'}", file=out)
    elif args.what == "user" and args.action == "delete":
        ok = store.delete_user(args.id)
        if ok:
            audit("user.delete", args.id)
        print("Deleted the account and its run log." if ok else "No such user.", file=out)
        return 0 if ok else 1
    elif args.what == "user":
        ok = store.set_disabled(args.id, args.action == "disable")
        if ok:
            audit("user." + args.action, args.id)
        print(("Disabled (signed out now)." if args.action == "disable" else "Enabled.") if ok else "No such user.", file=out)
        return 0 if ok else 1
    elif args.what == "activity":
        rows = store.activity(time.time() - args.days * 86400)
        print(f"Runs in the last {args.days:g} day(s), busiest first:", file=out)
        print(f"{'user':>5}  {'runs':>6}  {'timeouts':>8}  {'errors':>6}  {'seconds':>8}  {'last run':16}  state", file=out)
        for r in rows:
            print(f"{r['user_id']:>5}  {r['runs']:>6}  {r['timeouts'] or 0:>8}  {r['errors'] or 0:>6}  {r['seconds'] or 0:>8}  "
                  f"{when(r['last_run']):16}  {'disabled' if r['disabled'] else 'active'}", file=out)
    elif args.what == "audit":
        for a in store.actions(args.limit):
            print(f"{when(a['at'])}  {a['actor']:12}  {a['action']:15}  {a['target']:>5}  {a['detail']}", file=out)
    elif args.what == "backup":
        return run_backups(store, args.folder, args.keep, args.every_hours, args.prune_days, out)
    elif args.what == "restore":
        if not args.yes:
            print("This replaces every invite, user and run log entry with the backup's. Stop the server, then add --yes.", file=out)
            return 1
        store.restore(args.file)
        audit("restore", "", Path(args.file).name)
        print(f"Restored from {args.file}. Start the server again.", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
