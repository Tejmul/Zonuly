"""Social posts, the model part (social brief P9.3 step 3, 2026-12-06): batched classification on OpenRouter :free.

5–10 posts a call, through `openrouter.complete` (the free-only guard and the `llm_call` ledger, purpose
"social.classify"). The answer is validated with Pydantic — the schema below, one item per post, in order;
an answer that does not validate is retried once with the error, then the batch falls back to the rules.
(The brief names the `instructor` library for this; it wraps an OpenAI client and would go around the
ledger and the free-only guard, so the same validate-and-retry is done here on the ledgered client.)

Budget: ``social.llm_daily_calls`` (default 40) model calls a day for this purpose, counted in the ledger, inside
OpenRouter's own free cap (about 50 a day without credits; ``openrouter.outreach_reserve`` is kept for
drafting). When it is spent — or OpenRouter is off, or every free model is busy — the post keeps its rules
reading and is marked ``llm_model = "rules"``. Buying credits (≈1,000 free calls a day) is checkpoint A.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from jobhunter import CONFIG

log = logging.getLogger(__name__)

_S = CONFIG.get("social") or {}
DAILY_CALLS = int(_S.get("llm_daily_calls", 40))
BATCH = max(1, min(10, int(_S.get("llm_batch", 8))))
PURPOSE = "social.classify"

SYSTEM = ("You read social media posts about tech jobs and startups. For each post return one JSON object, "
          "in the same order, inside {\"posts\": [...]}. Use only what the post says: a field the post does not "
          "state is null (or [] / false). Never invent a company, a domain or a URL.")

PROMPT = """Classify these {n} posts. For each, return:
{{"i": <the post number>, "is_hiring": bool, "is_funding": bool, "company_name": str|null,
  "company_domain": str|null (only a domain written in the post, e.g. "acme.ai"), "roles": [str],
  "seniority": "intern"|"junior"|"mid"|"senior"|"any"|null,
  "remote_scope": "global"|"india_ok"|"region_locked"|"unknown"|"onsite",
  "locations": [str], "job_url": str|null (only a URL written in the post),
  "contact_mode": "ats"|"dm"|"email"|"form"|null, "confidence": number 0-1}}

{posts}

Answer with JSON only: {{"posts": [ ... {n} objects ... ]}}"""


class PostLabel(BaseModel):
    i: int
    is_hiring: bool = False
    is_funding: bool = False
    company_name: Optional[str] = None
    company_domain: Optional[str] = None
    roles: list[str] = Field(default_factory=list)
    seniority: Optional[Literal["intern", "junior", "mid", "senior", "any"]] = None
    remote_scope: Literal["global", "india_ok", "region_locked", "unknown", "onsite"] = "unknown"
    locations: list[str] = Field(default_factory=list)
    job_url: Optional[str] = None
    contact_mode: Optional[Literal["ats", "dm", "email", "form"]] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("company_domain")
    @classmethod
    def _domain(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        v = re.sub(r"^https?://", "", v.strip().lower()).split("/")[0].removeprefix("www.")
        return v if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", v) else None

    @field_validator("roles", "locations", mode="before")
    @classmethod
    def _list(cls, v):
        return [str(x) for x in v][:10] if isinstance(v, list) else []


class Batch(BaseModel):
    posts: list[PostLabel]


def calls_today() -> int:
    """Model calls made today for this purpose (the ledger, UTC day)."""
    from jobhunter import openrouter

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        conn = openrouter._conn()
        try:
            return int(conn.execute("SELECT count(*) FROM llm_call WHERE purpose = ? AND ts >= ?",
                                    (PURPOSE, day)).fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:
        return DAILY_CALLS                    # no ledger: spend nothing


def budget_left() -> int:
    return max(0, DAILY_CALLS - calls_today())


def parse(text: str, n: int) -> list[PostLabel]:
    """The model's answer → n labels in post order. ValueError when it does not validate."""
    raw = text.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise ValueError("no JSON object in the answer")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"not JSON: {e}") from e
    try:
        batch = Batch.model_validate(data)
    except ValidationError as e:
        raise ValueError(f"schema: {e.errors()[:2]}") from e
    by_i = {p.i: p for p in batch.posts}
    if not all(i in by_i for i in range(1, n + 1)):
        raise ValueError(f"expected posts 1..{n}, got {sorted(by_i)}")
    return [by_i[i] for i in range(1, n + 1)]


def label(texts: list[str], *, complete=None) -> tuple[list[PostLabel] | None, str]:
    """Label up to BATCH posts in one call. (labels, model) — or (None, why) when the budget is spent or the
    model will not answer; the caller then keeps the rules reading. `complete` is for tests."""
    from jobhunter import openrouter

    if not texts:
        return [], "none"
    if complete is None:
        if not openrouter.configured():
            return None, "rules: OpenRouter is not configured"
        if budget_left() <= 0:
            return None, f"rules: social.llm_daily_calls ({DAILY_CALLS}) spent today"
        complete = openrouter.complete
    body = "\n\n".join(f"POST {i}:\n{t[:1200]}" for i, t in enumerate(texts, 1))
    prompt = PROMPT.format(n=len(texts), posts=body)
    err = None
    for attempt in range(2):
        try:
            ans = complete(prompt if attempt == 0 else f"{prompt}\n\nYour last answer was invalid ({err}). "
                           "Return exactly the JSON asked for.", SYSTEM, json_mode=True, purpose=PURPOSE,
                           max_tokens=220 * len(texts) + 200)
        except Exception as e:  # noqa: BLE001 — LLMUnavailable, BudgetExceeded, RateLimited, network
            return None, f"rules: {type(e).__name__}: {str(e)[:120]}"
        try:
            return parse(ans.text, len(texts)), ans.model
        except ValueError as e:
            err = str(e)[:200]
            log.info("social classify: invalid answer (%s), attempt %d", err, attempt + 1)
    return None, f"rules: answer did not validate ({err})"


__all__ = ["PostLabel", "label", "parse", "budget_left", "calls_today", "DAILY_CALLS", "BATCH"]
