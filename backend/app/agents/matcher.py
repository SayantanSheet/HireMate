"""Matcher agent (RAG): how well does my resume fit this job?

Steps
  1. Chunk the resume (with overlap) and embed the chunks locally.
  2. For each job skill:
       a. exact  - the skill word is in the resume          -> matched (no AI needed)
       b. close  - top resume chunk is similar (cosine)     -> ask the LLM to verify
       c. else                                              -> missing
  3. The LLM verifies the "close" ones and writes 3 tips (structured output).
     Code lock: its evidence must be a real quote from the retrieved chunks.
  4. Python computes the score:  100 * matched_weight / total_weight
     (required skill = weight 2, nice-to-have = weight 1). The LLM never sets the score.
"""
from __future__ import annotations

from typing import Any, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm import AllModelsFailed, invoke_structured
from app.logging_setup import get_logger
from app.rag import Embedder, chunk_text, contains_term, cosine_matrix, default_embedder, norm
from app.schemas import MatchJudgement, MatchResult, SkillEvidence

log = get_logger(__name__)

REQUIRED_WEIGHT = 2
NICE_WEIGHT = 1
TOP_K = 3                # chunks retrieved per skill
SEMANTIC_MIN = 0.62      # below this similarity we do not even ask the LLM
MAX_EVIDENCE_CHARS = 300
SNIPPET_CHARS = 140      # exact-match evidence: a short window centred on the skill

SYSTEM_PROMPT = """You check whether a resume shows certain skills.
For each skill you get resume excerpts. Mark supported=true ONLY if an excerpt clearly shows
the skill (same tool, or a direct equivalent such as 'Postgres' for 'PostgreSQL').
For evidence, copy one sentence exactly from the excerpts. Never invent evidence.
Then give exactly 3 short, concrete tips to improve the fit, each about a DIFFERENT topic
(e.g. one missing skill to learn, one existing project to highlight, one resume wording change). Do not invent experience in the tips.
NEVER tell the candidate to add or list a MISSING skill on the resume: for a missing skill,
suggest learning it or building a small project with it first."""


def resume_corpus(profile: dict[str, Any]) -> str:
    """Text we search in: raw resume text if saved, else text rebuilt from the profile."""
    if profile.get("resume_text"):
        return profile["resume_text"]
    parts = [", ".join(profile.get("skills", []))]
    for e in profile.get("experience", []):
        parts.append(f"{e.get('role')} at {e.get('company')}. " + " ".join(e.get("achievements", [])))
    for p in profile.get("projects", []):
        parts.append(f"{p.get('name')}: {p.get('description', '')} " + ", ".join(p.get("technologies", [])))
    return "\n".join(parts)


def _best_sentence(chunk: str, term: str) -> str:
    """Shorten a chunk to the part around the skill, so evidence stays readable."""
    i = chunk.lower().find(norm(term))   # chunks are already single-spaced
    if i < 0 or len(chunk) <= SNIPPET_CHARS:
        return chunk[:SNIPPET_CHARS]
    start = max(0, i - SNIPPET_CHARS // 3)
    end = min(len(chunk), start + SNIPPET_CHARS)
    return ("…" if start else "") + chunk[start:end] + ("…" if end < len(chunk) else "")


LEARN_WORDS = ("learn", "build", "course", "tutorial", "practice", "certif", "study")


def safe_tips(tips: list[str], missing: list[str]) -> list[str]:
    """Code lock: a tip that mentions a MISSING skill must be about learning it,
    never about writing it on the resume (that would be an invented claim)."""
    terms = [t.strip() for s in missing for t in s.replace(" or ", "/").split("/") if t.strip()]
    kept = []
    for tip in tips:
        tip_norm = norm(tip)
        mentions_missing = any(contains_term(tip_norm, t) for t in terms)
        if mentions_missing and not any(w in tip_norm for w in LEARN_WORDS):
            log.info("Dropped a tip that suggested claiming a missing skill")
            continue
        kept.append(tip)
    return kept


def compute_score(matched_required: int, total_required: int, matched_nice: int, total_nice: int) -> int:
    total = REQUIRED_WEIGHT * total_required + NICE_WEIGHT * total_nice
    if total == 0:
        return 0
    got = REQUIRED_WEIGHT * matched_required + NICE_WEIGHT * matched_nice
    return round(100 * got / total)


def _fallback_tips(missing: list[str], matched: list[SkillEvidence]) -> list[str]:
    tips = [f"Learn the basics of {s} and add a small project that uses it." for s in missing[:2]]
    if matched:
        tips.append(f"Put your {matched[0].skill} experience near the top of your resume.")
    tips += ["Mirror the job's wording for skills you really have.",
             "Add one measurable result (that is true) to your most relevant project."]
    return tips[:3]


def match_profile_to_job(
    profile: dict[str, Any],
    job: dict[str, Any],
    models: Sequence[Any] | None = None,
    embedder: Embedder | None = None,
) -> MatchResult:
    required = list(dict.fromkeys(job.get("required_skills", [])))
    nice = [s for s in dict.fromkeys(job.get("nice_to_have_skills", [])) if s not in required]
    skills = [(s, True) for s in required] + [(s, False) for s in nice]

    corpus = resume_corpus(profile)
    corpus_norm = norm(corpus)
    chunks = chunk_text(corpus) or [corpus]
    chunks_norm = [norm(c) for c in chunks]

    matched: list[SkillEvidence] = []
    candidates: dict[str, list[str]] = {}   # skill -> retrieved chunks to verify
    missing: list[tuple[str, bool]] = []

    # --- retrieval: one embedding call for all chunks, one for all skills ---
    sims = None
    if skills and chunks:
        emb = embedder or default_embedder()
        sims = cosine_matrix(emb.embed_queries([s for s, _ in skills]), emb.embed_passages(chunks))

    for i, (skill, is_req) in enumerate(skills):
        if contains_term(corpus_norm, skill) or any(contains_term(norm(s), skill) for s in profile.get("skills", [])):
            # exact hit: evidence = chunk that contains the word (best-scoring one)
            hits = [j for j, c in enumerate(chunks_norm) if contains_term(c, skill)]
            j = max(hits, key=lambda j: sims[i][j]) if (hits and sims is not None) else (hits[0] if hits else 0)
            evidence = _best_sentence(chunks[j], skill) if hits else f"Listed in skills: {skill}"
            matched.append(SkillEvidence(skill=skill, evidence=evidence, how="exact", required=is_req))
            continue
        order = sims[i].argsort()[::-1][:TOP_K] if sims is not None else []
        top = [chunks[j] for j in order if sims[i][j] >= SEMANTIC_MIN]
        if top:
            candidates[skill] = top
        else:
            missing.append((skill, is_req))

    # --- LLM: verify close candidates + write tips (one call) ---
    tips: list[str] = []
    req_of = dict(skills)
    try:
        excerpts = "\n\n".join(
            f"SKILL: {s}\n" + "\n".join(f"- {c}" for c in cs) for s, cs in candidates.items()
        ) or "(no skills to verify)"
        prompt = (f"JOB: {job.get('title')} at {job.get('company') or 'unknown company'}\n"
                  f"MATCHED SKILLS: {', '.join(m.skill for m in matched) or 'none'}\n"
                  f"MISSING SKILLS: {', '.join(s for s, _ in missing) or 'none'}\n\n"
                  f"SKILLS TO VERIFY WITH RESUME EXCERPTS:\n{excerpts}")
        judgement = invoke_structured(MatchJudgement, [SystemMessage(SYSTEM_PROMPT), HumanMessage(prompt)], models)
        verdicts = {norm(v.skill): v for v in judgement.verdicts}
        tips = [t.strip() for t in judgement.tips if t.strip()]
    except AllModelsFailed as e:
        log.warning("Matcher LLM unavailable, using rule-based result: %s", e)
        verdicts = {}

    for skill, cs in candidates.items():
        v = verdicts.get(norm(skill))
        quote = (v.evidence.strip() if v else "")
        # code lock: evidence must really be in the retrieved resume text
        if v and v.supported and len(quote) >= 10 and any(norm(quote) in norm(c) for c in cs):
            matched.append(SkillEvidence(skill=skill, evidence=quote[:MAX_EVIDENCE_CHARS],
                                         how="semantic", required=req_of[skill]))
        else:
            missing.append((skill, req_of[skill]))

    missing_req = [s for s, r in missing if r]
    missing_nice = [s for s, r in missing if not r]
    m_req = sum(1 for m in matched if m.required)
    m_nice = len(matched) - m_req
    score = compute_score(m_req, len(required), m_nice, len(nice))

    # code lock: exactly 3 tips
    all_missing = missing_req + missing_nice
    tips = (safe_tips(tips, all_missing) + _fallback_tips(all_missing, matched))[:3]
    formula = (f"100 x ({REQUIRED_WEIGHT}x{m_req} + {NICE_WEIGHT}x{m_nice}) / "
               f"({REQUIRED_WEIGHT}x{len(required)} + {NICE_WEIGHT}x{len(nice)}) = {score}")
    log.info("Match: score=%d matched=%d missing=%d", score, len(matched), len(missing))
    return MatchResult(score=score, matched=matched, missing_required=missing_req,
                       missing_nice=missing_nice, tips=tips, formula=formula)
