"""Phase 3 demo: run the full agent team in the terminal.

  python -m scripts.agent --email you@example.com start <job_id>      # runs until it needs your approval
  python -m scripts.agent --email you@example.com resume <thread_id>  # continue later - even after a restart!
  python -m scripts.agent --email you@example.com status <thread_id>

--email picks the account. Runs started here are saved as that user's runs (they show up
in the web app too), and you can only resume/inspect your own runs.
"""
from __future__ import annotations

import argparse
import sys
import textwrap
import uuid
from datetime import datetime, timezone

from app.config import ConfigError
from app.db import DatabaseUnavailable
from app.sync_store import sync_db
from app.wiring import load_inputs, real_runner


def show(events) -> dict | None:
    last = None
    for e in events:
        if e["type"] == "node":
            print(f"  [{e['node']:>10}] {e['summary']}")
        elif e["type"] == "error":
            print(f"\nERROR: {e['message']}")
            return None
        else:
            last = e
    return last


def ask(runner, thread_id: str, st: dict) -> None:
    while st and st.get("waiting_for_human"):
        print("\n" + "=" * 70 + f"\nCOVER LETTER (v{st['letter_version']}, match {st['match']['score']}/100)\n" + "=" * 70)
        print("\n".join(textwrap.fill(p, 90) if p else "" for p in st["cover_letter"].split("\n")))
        review = st.get("review") or {}
        print("\nReviewer:", "APPROVED" if review.get("approved") else "NOT approved")
        for p in review.get("problems", []):
            print("  -", p)
        choice = input("\n[a]pprove / [e]dit / [f]eedback / [q]uit (resume later): ").strip().lower()
        if choice == "q":
            print(f"\nPaused. The state is saved in MongoDB. Continue with:\n  python -m scripts.agent resume {thread_id}")
            return
        if choice == "a":
            decision = {"action": "approve"}
        elif choice == "e":
            print("Paste your edited letter, then a line with only END:")
            lines = []
            while (line := input()) != "END":
                lines.append(line)
            decision = {"action": "edit", "text": "\n".join(lines)}
        elif choice == "f":
            decision = {"action": "feedback", "text": input("Your feedback: ")}
        else:
            continue
        st = show(runner.resume(thread_id, decision))
    if st and st.get("application_id"):
        print(f"\nSaved to applications (status 'ready'): {st['application_id']}")
        print("HireMate never applies for you - open the job page and apply yourself.")


def main() -> int:
    ap = argparse.ArgumentParser(prog="agent")
    ap.add_argument("--email", required=True, help="the account whose data to use")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start").add_argument("job_id")
    sub.add_parser("resume").add_argument("thread_id")
    sub.add_parser("status").add_argument("thread_id")
    args = ap.parse_args()
    try:
        runner = real_runner()
        user = sync_db().users.find_one({"email": args.email.strip().lower()})
        if not user:
            print(f"ERROR: no account for {args.email}. Sign up in the web app first.")
            return 1
        if args.cmd == "start":
            profile, job = load_inputs(user["_id"], args.job_id)
            if not profile or not job:
                print("ERROR: need a saved profile and a valid job id (see `python -m scripts.cli show jobs`).")
                return 1
            thread_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            sync_db().runs.insert_one({"_id": thread_id, "job_id": args.job_id, "status": "running", "events": [],
                                       "created_at": now, "updated_at": now, "user_id": user["_id"]})
            print(f"thread_id = {thread_id}\n")
            ask(runner, thread_id, show(runner.start(thread_id, args.job_id, profile, job)))
        else:
            if not sync_db().runs.find_one({"_id": args.thread_id, "user_id": user["_id"]}):
                print("ERROR: unknown thread_id.")   # same message for "not yours"
                return 1
            st = runner.status(args.thread_id)
            if not st["exists"]:
                print("ERROR: unknown thread_id.")
                return 1
            print(f"Loaded thread {args.thread_id} from MongoDB. next={st['next']} "
                  f"waiting_for_human={st['waiting_for_human']} application={st['application_id']}")
            if args.cmd == "resume":
                ask(runner, args.thread_id, st)
        return 0
    except (ConfigError, DatabaseUnavailable) as e:
        print(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
