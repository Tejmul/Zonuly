"""Release the board-index companies the hourly cleanup hid as "bare" (2026-12-06, Tejmul's OK).

    python scripts/release_board_companies.py --dry-run     # counts and examples, writes nothing
    python scripts/release_board_companies.py               # release → poll → re-check → website → fill

1. hygiene.release_board_companies(): agencies, hardware / non-software, fake names and duplicates stay
   quarantined; the rest are released (undo file in data/undo/, ids in the setting hygiene:released:…).
2. Poll their live boards (poller.poll with board_ids), so their roles reach the job table.
3. hygiene.regate_released(): a company whose polled roles hold no software title goes back to quarantine.
4. enrich.find_website() for the survivors with no website (keyless search + domain guesses, verified).
5. fill.run(ids=…) for the ones that now have a website: description, LinkedIn facts.

Each step is time-boxed and the whole run is logged to logs/release_board_companies.log (one JSON line a step).
The hourly tick keeps re-checking released companies (tick.hygiene_step → regate_released).
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import typer  # noqa: E402

from jobhunter import ROOT  # noqa: E402

LOG = ROOT / "logs" / "release_board_companies.log"


def _log(step: str, out: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "step": step, **out}, default=str) + "\n")
    print(step, json.dumps(out, default=str)[:600], flush=True)


def main(dry_run: bool = typer.Option(False, "--dry-run"),
         poll_s: int = typer.Option(5400, help="time box for the board poll"),
         website_s: int = typer.Option(4 * 3600, help="time box for the website search"),
         fill_s: int = typer.Option(3 * 3600, help="time box for the fill")) -> None:
    logging.basicConfig(level=logging.WARNING)
    from sqlmodel import col, select

    from jobhunter import enrich, fill, hygiene, poller
    from jobhunter.db import AtsBoard, Company, get_session, get_setting

    rel = hygiene.release_board_companies(dry_run=dry_run)
    _log("release", rel)
    if dry_run:
        return
    with get_session() as s:
        ids = json.loads(get_setting(s, hygiene.RELEASE_KEY, "[]") or "[]")
        boards = list(s.exec(select(AtsBoard.id).where(col(AtsBoard.company_id).in_(ids),
                                                       AtsBoard.status == "live")).all())
    _log("poll", poller.poll(None, budget_s=poll_s, board_ids=boards, rediscover=False))
    _log("regate", hygiene.regate_released())

    with get_session() as s:
        todo = [c.id for c in s.exec(select(Company).where(col(Company.id).in_(ids))).all()
                if c.status is None and not c.website and not c.domain]
    t0, found, tried = time.monotonic(), 0, 0
    for cid in todo:
        if time.monotonic() - t0 > website_s:
            break
        tried += 1
        try:
            found += bool(enrich.find_website(cid, keyless=True).get("website"))
        except Exception as e:  # noqa: BLE001 — one company must not end the run
            logging.warning("find_website %s: %s", cid, e)
        if tried % 100 == 0:
            _log("websites:progress", {"tried": tried, "found": found, "of": len(todo)})
    _log("websites", {"tried": tried, "found": found, "of": len(todo)})

    with get_session() as s:
        ready = [c.id for c in s.exec(select(Company).where(col(Company.id).in_(ids))).all()
                 if c.status is None and c.website]
    _log("fill", fill.run(ids=ready, budget_s=fill_s, linkedin_reads=0, people=False))
    _log("regate:after-fill", hygiene.regate_released())


if __name__ == "__main__":
    typer.run(main)
