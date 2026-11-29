"""Manage invites and users of a public deployment. Uses the same database as the server (CODEVIZ_DB).

    python -m backend.admin invite create --uses 30 --label "CS101 group A" --days 14
    python -m backend.admin invite list
    python -m backend.admin invite revoke 3
    python -m backend.admin user list
    python -m backend.admin user disable 12        (signs them out at once)
    python -m backend.admin user enable 12

An invite code is printed once when it is created; only its hash is stored.
"""
import argparse
import datetime
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.db import Store  # noqa: E402


def when(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "-"


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(prog="python -m backend.admin", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=os.environ.get("CODEVIZ_DB") or str(ROOT / "data" / "codeviz.db"))
    sub = parser.add_subparsers(dest="what", required=True)
    inv = sub.add_parser("invite").add_subparsers(dest="action", required=True)
    create = inv.add_parser("create")
    create.add_argument("--uses", type=int, default=1, help="how many people can sign up with it (default 1)")
    create.add_argument("--label", default="", help="a note for you, e.g. the class")
    create.add_argument("--days", type=float, default=None, help="expires after this many days (default: never)")
    inv.add_parser("list")
    revoke = inv.add_parser("revoke")
    revoke.add_argument("id", type=int)
    usr = sub.add_parser("user").add_subparsers(dest="action", required=True)
    usr.add_parser("list")
    for name in ("disable", "enable"):
        usr.add_parser(name).add_argument("id", type=int)
    args = parser.parse_args(argv)
    store = Store(args.db)

    if args.what == "invite" and args.action == "create":
        invite_id, code = store.create_invite(args.uses, args.label, args.days)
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
        print("Revoked." if ok else "No such invite.", file=out)
        return 0 if ok else 1
    elif args.what == "user" and args.action == "list":
        print(f"{'id':>4}  {'invite':>6}  {'runs':>6}  {'joined':16}  state", file=out)
        for u in store.list_users():
            print(f"{u['id']:>4}  {u['invite_id'] or '-':>6}  {u['runs']:>6}  {when(u['created_at']):16}  "
                  f"{'disabled' if u['disabled'] else 'active'}", file=out)
    elif args.what == "user":
        ok = store.set_disabled(args.id, args.action == "disable")
        print(("Disabled (signed out now)." if args.action == "disable" else "Enabled.") if ok else "No such user.", file=out)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
