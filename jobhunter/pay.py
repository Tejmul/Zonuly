"""Pay in US dollars a year (2026-12-06, master brief P7) — the pay-first ranking's first input.

A posting's stated range is parsed at scrape time into INR lakhs a year (normalize.parse_salary: "$X–$Y",
"€X–Y", "₹X LPA", "k", hourly ×2,080, monthly ×12; Ashby compensation, Greenhouse pay transparency and
Lever salaryRange feed salary_raw). Here it becomes USD with the static `targeting.fx_usd` table, and is
judged against the targets:

    floor   targeting.pay_floor_usd   (24,000)  below = not a target
    target  targeting.pay_target_usd  (50,000)
    upside  targeting.pay_upside_usd  (100,000) pay_max_usd at or above it AND the role can hire from
                                                India (remote_policy india_explicit / worldwide)

pay_source: posted (the posting states it) | inferred (a company-level figure: a stated PPO). No figure
is "unknown" — never "below". The ₹20 LPA rule applies only to the India lane (india.pay_proved).

Pure functions. Layering: normalize only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from jobhunter import CONFIG
from jobhunter import normalize as norm

_T = CONFIG.get("targeting") or {}
FLOOR_USD = float(_T.get("pay_floor_usd", 24000))
TARGET_USD = float(_T.get("pay_target_usd", 50000))
UPSIDE_USD = float(_T.get("pay_upside_usd", 100000))
#: units of each currency per 1 USD (static; fx_updated says when — a test fails past 60 days)
FX_USD: dict[str, float] = {str(k).upper(): float(v) for k, v in (_T.get("fx_usd") or {}).items()} or {
    "USD": 1.0, "INR": norm.RATES_TO_INR["USD"]}
FX_UPDATED: str | None = str(_T["fx_updated"]) if _T.get("fx_updated") else None


@dataclass(frozen=True)
class Pay:
    min_usd: float | None
    max_usd: float | None
    source: str | None            # posted | inferred | None
    confidence: float             # 1.0 posted, 0.3 inferred, 0 unknown
    quote: str | None = None

    @property
    def mid_usd(self) -> float | None:
        vals = [v for v in (self.min_usd, self.max_usd) if v]
        return sum(vals) / len(vals) if vals else None

    @property
    def known(self) -> bool:
        return self.mid_usd is not None


def usd(amount: float | None, currency: str = "INR") -> float | None:
    if amount is None:
        return None
    rate = FX_USD.get((currency or "USD").upper())
    if not rate:
        return None
    return round(amount / rate, 0)


def lpa_to_usd(lpa: float | None) -> float | None:
    return usd(lpa * 100_000, "INR") if lpa else None


def job_pay(job, company=None) -> Pay:
    """A role's pay: its own stated range, else its stated PPO, else the company's stated PPO (inferred)."""
    lo, hi = getattr(job, "salary_min_lpa", None), getattr(job, "salary_max_lpa", None)
    if lo or hi:
        return Pay(lpa_to_usd(lo or hi), lpa_to_usd(hi or lo), "posted", 1.0, getattr(job, "salary_raw", None))
    ppo = getattr(job, "ppo_lpa", None)
    if ppo:
        return Pay(lpa_to_usd(ppo), lpa_to_usd(ppo), "posted", 1.0, f"stated conversion package ₹{ppo:g} LPA")
    cppo = getattr(company, "ppo_lpa", None) if company is not None else None
    ev = getattr(company, "ppo_evidence", None) if company is not None else None
    if cppo and entry_level_evidence(ev) and not (_in_india(getattr(job, "location", None)) and not _INR.search(ev)):
        return Pay(lpa_to_usd(cppo), lpa_to_usd(cppo), "inferred", 0.3,
                   getattr(company, "ppo_evidence", None) or f"company PPO ₹{cppo:g} LPA")
    return Pay(None, None, None, 0.0)


#: company.ppo_lpa is filled by several channels and most of it is another role's range ("Senior Data Engineer:
#: $190k – …") or a senior levels.fyi figure — not what a fresher would be paid. Only an entry-level figure or a
#: stated conversion package counts as the company's inferred fresher pay (2026-12-06, the first Today's 10
#: showed "$432k (inferred)").
_ENTRY = re.compile(r"levels\.fyi (?:lowest|L1\b|L2\b|E1\b|E2\b|IC1\b|SDE ?I\b|SWE ?I\b|Software Engineer I\b|"
                    r"Associate|Entry|New Grad|Junior|Engineer I\b)|\bppo\b|pre[- ]placement|conversion (?:offer|package)|"
                    r"new[- ]grad", re.I)


# a levels.fyi dollar figure is the US ladder: it says nothing about what an India-located role pays
_INR = re.compile(r"₹|\binr\b|\blpa\b|lakh|\bcr(?:ore)?\b", re.I)
_INDIA_LOC = re.compile(r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|chennai|delhi|gurgaon|gurugram|noida|"
                        r"kolkata|ahmedabad|kochi|jaipur|chandigarh|indore|coimbatore)\b", re.I)


def _in_india(location: str | None) -> bool:
    return bool(location and _INDIA_LOC.search(location))


def entry_level_evidence(evidence: str | None) -> bool:
    return bool(evidence and _ENTRY.search(evidence))


def verdict(p: Pay) -> str:
    """ok | below | unknown — against the floor (the top of the range is what an offer can reach)."""
    if not p.known:
        return "unknown"
    return "ok" if (p.max_usd or p.mid_usd or 0) >= FLOOR_USD else "below"


def upside(p: Pay, eligible: bool) -> bool:
    """The posting's own range reaches $100k and the role can hire from India. Never from an inferred figure."""
    return bool(eligible and p.source == "posted" and p.max_usd and p.max_usd >= UPSIDE_USD)


def fx_age_days(today: date | None = None) -> int | None:
    if not FX_UPDATED:
        return None
    return ((today or date.today()) - date.fromisoformat(FX_UPDATED[:10])).days


__all__ = ["FLOOR_USD", "FX_USD", "Pay", "TARGET_USD", "UPSIDE_USD", "entry_level_evidence", "fx_age_days", "job_pay",
           "lpa_to_usd",
           "upside", "usd", "verdict"]
