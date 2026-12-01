"""HireMate command line (Phase 1).

  python -m scripts.cli --email you@example.com resume path/to/resume.pdf
  python -m scripts.cli --email you@example.com job --file job.txt
  python -m scripts.cli --email you@example.com job --url https://company.com/careers/123
  python -m scripts.cli --email you@example.com match <job_id>
  python -m scripts.cli --email you@example.com show profile
  python -m scripts.cli --email you@example.com show jobs

--email picks whose data to use (sign up in the web app first). Like the API, the CLI only
reaches that user's data, through repository.UserData.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app import db, repository
from app.agents.matcher import match_profile_to_job
from app.agents.job_analyzer import JobSourceError, analyze_job, load_job_from_url
from app.agents.resume_parser import ResumeError, parse_resume, read_pdf_text
from app.config import ConfigError
from app.llm import AllModelsFailed


class UnknownUser(RuntimeError):
    pass


async def user_data_for(email: str) -> repository.UserData:
    user = await repository.get_user_by_email(email.strip().lower())
    if not user:
        raise UnknownUser(f"No account for {email}. Sign up in the web app first.")
    return repository.UserData(user["_id"])


async def cmd_resume(args) -> None:
    text = read_pdf_text(args.pdf)
    # the LLM call is blocking; run it in a thread so the event loop stays free
    profile = await asyncio.to_thread(parse_resume, text)
    await args.repo.save_profile(profile, resume_text=text)
    print(f"Saved profile for: {profile.name or '(name not found)'}")
    print(f"  skills: {len(profile.skills)}  experience: {len(profile.experience)}  "
          f"education: {len(profile.education)}  projects: {len(profile.projects)}")


async def cmd_job(args) -> None:
    if args.url:
        text, sources = await asyncio.to_thread(load_job_from_url, args.url)
        job = await asyncio.to_thread(analyze_job, text, None, args.url, sources)
    else:
        text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        job = await asyncio.to_thread(analyze_job, text)
    job_id = await args.repo.save_job(job, text)
    print(f"Saved job {job_id}: {job.title} @ {job.company or '?'} ({job.location or '?'})")
    print(f"  required: {', '.join(job.required_skills) or '-'}")
    print(f"  nice to have: {', '.join(job.nice_to_have_skills) or '-'}")
    if job.sources:
        print(f"  sources: {', '.join(job.sources)}")


async def cmd_match(args) -> None:
    profile = await args.repo.get_profile(with_text=True)
    job = await args.repo.get_job(args.job_id)
    if not profile:
        raise ResumeError("No profile saved. Run `resume <pdf>` first.")
    if not job:
        raise JobSourceError(f"No job with id {args.job_id}. See `show jobs`.")
    print("Matching (first run downloads the embedding model, ~130 MB)...")
    match = await asyncio.to_thread(match_profile_to_job, profile, job)
    await args.repo.save_match(args.job_id, match)
    print(f"\nScore: {match.score}/100   ({match.formula})")
    print("\nMatched skills:")
    for m in match.matched:
        print(f"  [{m.how}] {m.skill}: \"{m.evidence}\"")
    print(f"\nMissing required: {', '.join(match.missing_required) or '-'}")
    print(f"Missing nice-to-have: {', '.join(match.missing_nice) or '-'}")
    print("\nTips:")
    for t in match.tips:
        print(f"  - {t}")


async def cmd_show(args) -> None:
    data = await args.repo.get_profile() if args.what == "profile" else await args.repo.list_jobs()
    # shows on YOUR terminal only; nothing is logged
    print(json.dumps(data, indent=2, default=str) if data else "Nothing saved yet.")


async def main() -> int:
    parser = argparse.ArgumentParser(prog="hiremate")
    parser.add_argument("--email", required=True, help="the account whose data to use")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("resume", help="parse a resume PDF and save the profile")
    p.add_argument("pdf")
    p = sub.add_parser("job", help="analyze a job (file, stdin or URL) and save it")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--file")
    g.add_argument("--url")
    p = sub.add_parser("match", help="match your profile against a saved job")
    p.add_argument("job_id")
    p = sub.add_parser("show", help="print saved data")
    p.add_argument("what", choices=["profile", "jobs"])
    args = parser.parse_args()

    handlers = {"resume": cmd_resume, "job": cmd_job, "match": cmd_match, "show": cmd_show}
    try:
        await db.connect()
        await db.ensure_indexes()
        args.repo = await user_data_for(args.email)
        await handlers[args.cmd](args)
        return 0
    except (UnknownUser, ConfigError, db.DatabaseUnavailable, ResumeError, JobSourceError, AllModelsFailed) as e:
        print(f"ERROR: {e}", file=sys.stderr)  # friendly, expected errors
        return 1
    finally:
        await db.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
