"""Remove every stored address that has no proof of where it was found (2026-12-05).

Tejmul: "permanently remove every guessed email address from the ZoNuLy SQLite database and make
sure guessed emails can never be added again". Approved with option A: on top of no proof,
bounced, fake-looking and pattern-sourced addresses, every address whose only proof is a
data-broker page goes too; the `u003e…` scraper artefacts go as fake-looking.
Second pass, same day ("i see the guessed mails are not removed firstname.lastname@company.com …
remove them", option "All name-shaped, everywhere"): an address that is just the person's name in
a pattern goes unless they replied from it or mail to it was delivered (email_proof.name_shaped).

    python scripts/remove_unproved_emails.py            # dry run: counts and samples, writes nothing
    python scripts/remove_unproved_emails.py --apply    # one transaction
    ... --batch cleanup-2026-12-05-name-shaped           # the label written on each email_removed row

What --apply does, and nothing else:
  * every kept address gets email_source / email_proof_url / email_evidence (email_proof.derive);
  * every removed address is written to `email_removed` (the review record and the blocklist), then
    cleared from its field — the person, their LinkedIn, GitHub and company stay;
  * a bounced mailable address is also kept as `dead_email` with status "bounced";
  * unsent drafts (not sent / replied / failed / rejected) addressed to a removed address become
    "rejected" with the reason; the sent history is not touched;
  * then the address-proof triggers are installed (db.install_proof_triggers).
"""

from __future__ import annotations

import argparse
import random
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobhunter import email_proof  # noqa: E402
from jobhunter.db import DB_PATH  # noqa: E402

BATCH = "cleanup-2026-12-05"
OPEN_DRAFT = ("sent", "replied", "failed", "rejected")


def load(con: sqlite3.Connection):
    con.row_factory = sqlite3.Row
    checks = {}
    for r in con.execute("select address, verdict, source, detail from email_check"):
        checks[(r["address"] or "").lower()] = r
    replied = {}
    for r in con.execute("select lower(e.to_email) a, e.id, e.gmail_thread_id t from email e "
                         "join reply r on r.email_id = e.id where e.to_email is not null order by e.id"):
        replied.setdefault(r["a"], (r["id"], r["t"]))
    bounced = {r[0] for r in con.execute(
        "select lower(to_email) from email where to_email is not null "
        "and (status = 'bounced' or lower(coalesce(error, '')) like '%bounce%')")}
    delivered = {r[0] for r in con.execute(
        "select lower(to_email) from email where to_email is not null and status in ('sent', 'replied') "
        "and lower(coalesce(error, '')) not like '%bounce%'")} - bounced
    rows = con.execute("""
        select c.id, c.company_id, c.name, co.name company, c.email, c.email_unverified, c.email_status,
               c.email_verified_by, c.source, c.research_notes, c.github, c.handle, c.linkedin, c.dead_email
        from contact c join company co on co.id = c.company_id
        where coalesce(c.email, '') <> '' or coalesce(c.email_unverified, '') <> ''""").fetchall()
    try:
        blocked = {r[0] for r in con.execute("select address from email_removed")}
    except sqlite3.OperationalError:          # first run: the table does not exist yet
        blocked = set()
    return rows, checks, replied, bounced, delivered, blocked


def judge(rows, checks, replied, bounced, delivered=frozenset(), blocked=frozenset()):
    """[(row, field, address, Proof | None, [reasons])] for every stored address."""
    out = []
    for r in rows:
        for field in ("email", "email_unverified"):
            addr = email_proof.norm(r[field])
            if not addr:
                continue
            chk = checks.get(addr)
            rep = replied.get(addr)
            proof = email_proof.derive(
                addr, source=r["source"], notes=r["research_notes"], github=r["github"], handle=r["handle"],
                linkedin=r["linkedin"], verified_by=r["email_verified_by"] if field == "email" else None,
                check_source=chk["source"] if chk else None, check_verdict=chk["verdict"] if chk else None,
                check_detail=chk["detail"] if chk else None,
                replied_email_id=rep[0] if rep else None, replied_thread=rep[1] if rep else None,
                name=r["name"], delivered=addr in delivered)
            reasons = email_proof.removal_reasons(addr, proof, email_status=r["email_status"],
                                                  dead_email=r["dead_email"], bounced_sent=addr in bounced,
                                                  mailable=field == "email")
            if addr in blocked and "on the removed-address blocklist" not in reasons:
                reasons.append("on the removed-address blocklist")    # removed from another person earlier
            out.append((r, field, addr, proof if isinstance(proof, email_proof.Proof) else None, reasons))
    return out


def report(judged) -> dict:
    tot = Counter((f, "remove" if why else "keep") for _, f, _, _, why in judged)
    reasons = Counter((f, w.split(":")[0]) for _, f, _, _, why in judged for w in why)
    kept_by = Counter((f, p.source) for _, f, _, p, why in judged if not why)
    per = defaultdict(lambda: [0, 0])
    for r, _, _, _, why in judged:
        per[r["id"]][0] += 1
        per[r["id"]][1] += bool(why)
    left = sum(1 for a, b in per.values() if a == b)
    print("addresses by field and verdict:")
    for k, v in sorted(tot.items()):
        print(f"  {k[0]:17} {k[1]:7} {v:>6}")
    print("remove reasons (an address can carry several):")
    for k, v in sorted(reasons.items(), key=lambda x: -x[1]):
        print(f"  {k[0]:17} {k[1]:36} {v:>6}")
    print("kept, by proof:")
    for k, v in sorted(kept_by.items(), key=lambda x: -x[1]):
        print(f"  {k[0]:17} {k[1]:10} {v:>6}")
    removed = sum(v for k, v in tot.items() if k[1] == "remove")
    print(f"total removed {removed}; people left with no address {left}")
    return {"removed": removed, "left": left, "mailable_removed": tot[("email", "remove")],
            "mailable_kept": tot[("email", "keep")]}


def apply(con: sqlite3.Connection, judged) -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
    removed_addrs: dict[str, str] = {}
    kept_proof: dict[int, email_proof.Proof] = {}
    for r, field, addr, proof, why in judged:
        if not why:
            # the mailable address's proof wins when a contact holds both
            if field == "email" or r["id"] not in kept_proof:
                kept_proof[r["id"]] = proof
    stats = Counter()
    # one UPDATE per contact (both fields and the proof together), and the blocklist rows only
    # after every field is cleared: the triggers check the row as a whole, so a half-cleared
    # contact holding an address that is already blocklisted would abort the transaction.
    per: dict[int, dict] = defaultdict(lambda: {"null": set(), "row": None, "why": []})
    for r, field, addr, proof, why in judged:
        per[r["id"]]["row"] = r
        if why:
            per[r["id"]]["null"].add(field)
            per[r["id"]]["why"].append((field, addr, proof, why))
    con.execute("BEGIN IMMEDIATE")
    try:
        for cid, d in per.items():
            sets, args = [], []
            if "email" in d["null"]:
                sets.append("email = null, email_verified_by = null")
                if any(f == "email" and any(w.startswith("bounced") for w in why) for f, _, _, why in d["why"]):
                    sets.append("dead_email = ?, email_status = 'bounced'")
                    args.append(next(a for f, a, _, _ in d["why"] if f == "email"))
            if "email_unverified" in d["null"]:
                sets.append("email_unverified = null")
            p = kept_proof.get(cid)
            if p is not None:
                sets.append("email_source = ?, email_proof_url = ?, email_evidence = ?")
                args += [p.source, p.url, p.evidence[:500]]
                stats["kept_contacts_proof_written"] += 1
            else:
                sets.append("email_source = null, email_proof_url = null, email_evidence = null")
            if sets:
                con.execute(f"update contact set {', '.join(sets)} where id = ?", (*args, cid))
        for cid, d in per.items():
            r = d["row"]
            for field, addr, proof, why in d["why"]:
                con.execute(
                    "insert into email_removed (address, contact_id, company_id, field, reasons, proof_type, proof_url, batch, removed_at) "
                    "values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (addr, cid, r["company_id"], field, "; ".join(why), proof.source if proof else None,
                     proof.url if proof else None, BATCH, now))
                removed_addrs[addr] = "; ".join(why)
                stats[f"removed_{field}"] += 1
        # a contact with no address left carries no proof either
        con.execute("update contact set email_source = null, email_proof_url = null, email_evidence = null "
                    "where coalesce(email, '') = '' and coalesce(email_unverified, '') = '' "
                    "and (email_source is not null or email_proof_url is not null)")
        for eid, to, status in con.execute("select id, lower(to_email), status from email where to_email is not null").fetchall():
            if to in removed_addrs and status not in OPEN_DRAFT:
                con.execute("update email set status = 'rejected', error = ? where id = ?",
                            (f"address removed {BATCH}: {removed_addrs[to]}"[:300], eid))
                stats["drafts_rejected"] += 1
        bad = con.execute("""select count(*) from contact
            where (coalesce(email, '') <> '' or coalesce(email_unverified, '') <> '')
              and (coalesce(email_source, '') not in ('page', 'github', 'provider', 'replied')
                   or trim(coalesce(email_proof_url, '')) = '')""").fetchone()[0]
        if bad:
            raise RuntimeError(f"{bad} stored addresses would be left without proof — rolled back")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return dict(stats)


def main() -> None:
    global BATCH
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write, in one transaction")
    ap.add_argument("--samples", type=int, default=0, help="print N random removed and N kept")
    ap.add_argument("--batch", default=None, help="label for the email_removed rows")
    a = ap.parse_args()
    BATCH = a.batch or BATCH
    if a.apply:
        from jobhunter.db import init_db

        init_db()   # columns, the email_removed table, the triggers — before the transaction
        con = sqlite3.connect(DB_PATH, isolation_level=None, timeout=60)
    else:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    judged = judge(*load(con))
    summary = report(judged)
    if a.samples:
        random.seed(5)
        rem = [j for j in judged if j[4]]
        kept = [j for j in judged if not j[4]]
        print("\nREMOVED")
        for r, f, addr, p, why in random.sample(rem, min(a.samples, len(rem))):
            print(f"  {addr:45} {f:16} {'; '.join(why)[:60]}")
        print("KEPT")
        for r, f, addr, p, why in random.sample(kept, min(a.samples, len(kept))):
            print(f"  {addr:45} {f:16} {p.source:8} {p.url[:70]}")
    if a.apply:
        print("\napplied:", apply(con, judged))
    else:
        print("\ndry run — nothing written. Add --apply to run it.")


if __name__ == "__main__":
    main()
