"""Every stored address carries its proof — where it was found — or it is not stored.

2026-12-05, Tejmul: "permanently remove every guessed email address … make sure guessed emails can
never be added again". An address may sit on a contact (`email`, mailable, or `email_unverified`,
waiting for a mail-server check) only with:

    email_source     page | github | provider | replied     — how it was found
    email_proof_url  where: the page, the GitHub profile, the person's LinkedIn (the provider's
                     input), the Gmail thread — or a `zonuly:` reference to the stored record when
                     the finding has no public URL (an Apify check, a Hunter search)
    email_evidence   one line a person can read

and never when it is on the removed-address blocklist (`email_removed`), looks generated or like a
placeholder, or came from a data-broker page (signalhire, rocketreach, leadiq, contactout …: those
sites publish addresses they built from name patterns themselves, which is what a guess is).

This module is pure: no database, no network. `db._only_verified_addresses` (the write hook),
the SQLite triggers, the one-off cleanup and the sender's last check all call it, so there is one
rule, not four copies of it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: The only provenance an address may have.
ALLOWED_SOURCES: tuple[str, ...] = ("page", "github", "provider", "replied")

#: Contact-data brokers. Their pages are not evidence that an address exists: they render
#: `first.last@domain` from a name and a domain the same way our old pattern step did.
BROKER_HOSTS: tuple[str, ...] = (
    "signalhire", "rocketreach", "leadiq", "contactout", "prospeo", "easyleadz", "aeroleads",
    "find-lead", "datanyze", "seamless", "clay", "emailverifierapi", "zoominfo", "6sensehq",
    "anymailfinder", "mailsfinder", "apollo", "lusha", "snov", "uplead", "adapt", "salesql",
    "getprospect", "lead411", "voilanorbert", "skrapp", "kaspr", "cognism", "contactsout",
)
_BROKER = re.compile(
    r"^https?://(?:[a-z0-9-]+\.)*(?:" + "|".join(re.escape(h) for h in BROKER_HOSTS) + r")\.[a-z.]+(?:/|$)", re.I)

#: A UUID or a token: a machine made it, not a person (`f9d1bc0f385a408ca7371e6825e5596d@dumroo.ai`).
#: Digits-only locals are NOT matched — 648178158@qq.com is a QQ account, s8901489@gmail.com a student.
_TOKEN = re.compile(r"^[0-9a-f]{16,}$")
#: The whole local part is a template word: firstname@, first.last@, john.doe@, xxx@ …
_PLACEHOLDER = re.compile(
    r"^(example|test|noreply|no-reply|donotreply|do-not-reply|your|yourname|your\.name|yourmail|"
    r"firstname|lastname|first\.last|firstname\.lastname|first_last|name|user|username|"
    r"john\.?doe|jane\.?doe|johndoe|janedoe|x{3,}|abc|foo|bar|foo\.bar)$")
_PLACEHOLDER_DOMAIN = re.compile(
    r"@(example\.(com|org|net)|domain\.com|email\.com|test\.com|wixpress\.com|[^@]*\.local|"
    r"users\.noreply\.github\.com)$")
_ADDR = re.compile(r"^[^@\s<>\"]+@[a-z0-9.-]+\.[a-z]{2,}$")   # o'brien@ is a real mailbox
_PUBLISHED = re.compile(r"published at (https?://\S+)")


def norm(addr: str | None) -> str:
    """Lower-case, trimmed; '' for nothing."""
    return (addr or "").strip().lower()


def looks_fake(addr: str | None) -> str | None:
    """Why this address is a placeholder or machine-made, or None when it reads like a mailbox."""
    a = norm(addr)
    if not a:
        return None
    local, _, domain = a.partition("@")
    if "u003c" in local or "u003e" in local or any(ch in a for ch in "<>\"="):
        return "markup in the address"
    if not _ADDR.match(a):
        return "not an address"
    if _TOKEN.match(local):
        return "generated local part"
    if _PLACEHOLDER_DOMAIN.search(a):
        return "placeholder domain"
    if _PLACEHOLDER.match(local):
        return "placeholder local part"
    return None


def _name_parts(name: str | None) -> list[str]:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return [p for p in re.split(r"[^a-z]+", plain) if p]


def name_shaped(addr: str | None, name: str | None) -> str | None:
    """The name pattern this address follows (`first.last`, `flast`, `first` …), or None.

    2026-12-05, Tejmul: "i see the guessed mails are not removed firstname.lastname@company.com
    which are in this pattern remove them". An address that is just the person's name in a
    pattern is what a guesser builds — our old pattern step, a data broker, the Apify finder (it
    renders first.last@ and asks the mail server, and kapture.cx bounced anyway). Such an address
    stays only when it is proved by use: they replied, or mail to it was delivered (`derive`)."""
    a = norm(addr)
    parts = _name_parts(name)
    if "@" not in a or len(parts) < 2:
        return None
    local = a.split("@", 1)[0]
    f = parts[0]
    if local == f:
        return "first"
    # every later word may be the surname: a middle name, or a scraped tail ("Christof Wegmann
    # Unite Tokyo" is christof.wegmann@) must not hide the pattern
    for l in parts[1:]:
        forms = {f"{f}.{l}": "first.last", f"{f}_{l}": "first_last", f"{f}-{l}": "first-last",
                 f"{f}{l}": "firstlast", f"{f[0]}{l}": "flast", f"{f[0]}.{l}": "f.last",
                 f"{f}.{l[0]}": "first.l", f"{f}{l[0]}": "firstl", f"{l}.{f}": "last.first"}
        if local in forms:
            return forms[local]
    return None


def broker(url: str | None) -> str | None:
    """The data broker a URL belongs to, or None."""
    m = _BROKER.match((url or "").strip())
    if not m:
        return None
    host = re.sub(r"^https?://", "", m.group(0), flags=re.I).split("/")[0].lower()
    return host.removeprefix("www.")


@dataclass(frozen=True)
class Proof:
    source: str        # one of ALLOWED_SOURCES
    url: str           # never empty
    evidence: str


def derive(addr: str | None, *, source: str | None = None, notes: str | None = None,
           github: str | None = None, handle: str | None = None, linkedin: str | None = None,
           verified_by: str | None = None, check_source: str | None = None, check_verdict: str | None = None,
           check_detail: str | None = None, replied_email_id: int | None = None,
           replied_thread: str | None = None, given_source: str | None = None,
           given_url: str | None = None, given_evidence: str | None = None, name: str | None = None,
           delivered: bool = False) -> Proof | str:
    """The proof this address has, or the reason it has none (a str).

    Order is strongest first: a reply, a provider's verified finding, a published page, a commit.
    `given_*` is what the writer stated itself; it is accepted when it is complete and not a
    broker page. A refusal is a short reason: "looks fake: …", "data-broker page: …", "no proof",
    "name-shaped: …" (the person's name in a pattern, not proved by a reply or a delivery).
    """
    a = norm(addr)
    if not a:
        return "no address"
    fake = looks_fake(a)
    if fake:
        return f"looks fake: {fake}"
    src = (source or "").strip().lower()
    note = notes or ""
    if src in ("pattern", "patterns", "addresses"):
        return "pattern source"
    shape = name_shaped(a, name)
    if shape and replied_email_id is None and not delivered and verified_by != "delivered":
        return f"name-shaped: {shape}, built from the name and never proved by a reply or a delivery"

    if (given_source or "") in ALLOWED_SOURCES and (given_url or "").strip():
        b = broker(given_url)
        if b and given_source == "page":
            return f"data-broker page: {b}"
        return Proof(given_source, given_url.strip(), (given_evidence or "").strip() or f"stated by the writer ({given_source})")

    if replied_email_id is not None:
        url = f"https://mail.google.com/mail/u/0/#all/{replied_thread}" if replied_thread and not str(
            replied_thread).startswith("dryrun:") else f"zonuly:email/{replied_email_id}"
        return Proof("replied", url, f"they replied to email {replied_email_id}")

    apify_checked = (check_source == "apify" and check_verdict == "safe") or verified_by == "apify"
    if apify_checked or "actor:" in note:
        url = (linkedin or github or "").strip() or f"zonuly:email_check/{a}"
        ev = (check_detail or "").strip() if apify_checked else ""
        if not ev:
            m = re.search(r"(?:found|address) via (actor:[^\s(]+)[^\n]*", note)
            ev = f"Apify {m.group(0)}" if m else "Apify LinkedIn email search"
        return Proof("provider", url, ev[:300])

    m = _PUBLISHED.search(note)
    if m:
        url = m.group(1).rstrip(").,;")
        b = broker(url)
        if b:
            return f"data-broker page: {b}"
        return Proof("page", url, f"address published at {url}")

    if src == "hunter" or "hunter" in note.lower():
        domain = a.split("@", 1)[1]
        return Proof("provider", f"https://hunter.io/search/{domain}", "Hunter domain search")

    if src == "github":
        login = (handle or "").strip() or (github or "").rstrip("/").rsplit("/", 1)[-1].strip()
        if login:
            url = (github or "").strip() or f"https://github.com/{login}"
            ev = "commit author email in the company org's commits (github_miner)"
            if verified_by == "delivered":
                ev += "; delivered, no bounce"
            return Proof("github", url, ev)

    return "no proof"


def removal_reasons(addr: str | None, proof: Proof | str, *, email_status: str | None = None,
                    dead_email: str | None = None, bounced_sent: bool = False,
                    mailable: bool = False) -> list[str]:
    """Every reason this stored address must go (empty: it stays). Used by the cleanup; the
    write hook refuses on `derive` alone, because a bounce is recorded after the write."""
    a = norm(addr)
    out: list[str] = []
    if isinstance(proof, str):
        out.append(proof)
    st = (email_status or "").strip()
    if bounced_sent or (dead_email and norm(dead_email) == a):
        out.append("bounced")
    elif not mailable and st in ("bounced", "fake:dead", "fake:invalid"):
        out.append("bounced or mailbox does not exist")
    return out


__all__ = ["ALLOWED_SOURCES", "BROKER_HOSTS", "Proof", "broker", "derive", "looks_fake", "name_shaped", "norm",
           "removal_reasons"]
