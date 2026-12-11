"""Submit every URL in the live sitemap to IndexNow, once (2026-12-12). After this, the tick submits only what changes
(jobhunter/indexnow.py).

    python scripts/indexnow_submit_sitemap.py            # read https://zonuly.tejmul.in/sitemap.xml, submit it all
    python scripts/indexnow_submit_sitemap.py --dry-run  # count the URLs, submit nothing

Needs INDEXNOW_KEY in .env, and the same key live at https://zonuly.tejmul.in/<key>.txt (checked first).
"""

from __future__ import annotations

import argparse
import logging
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobhunter import indexnow  # noqa: E402

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def locs(url: str, http: httpx.Client) -> list[str]:
    """The URLs a sitemap lists; a sitemap index is followed into each of its files."""
    r = http.get(url)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    if root.tag == f"{NS}sitemapindex":
        out: list[str] = []
        for loc in root.iter(f"{NS}loc"):
            out += locs(loc.text.strip(), http)
        return out
    return [loc.text.strip() for loc in root.iter(f"{NS}loc") if loc.text]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="count the URLs; submit nothing")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    key = indexnow.key()
    if not key:
        print("INDEXNOW_KEY is not set in .env")
        return 1
    with httpx.Client(timeout=60, follow_redirects=True,
                      headers={"User-Agent": "ZoNuLy/1.0 (+https://zonuly.tejmul.in)"}) as http:
        k = http.get(indexnow.key_location(key))
        if k.status_code != 200 or k.text.strip() != key:
            print(f"the key file {indexnow.SITE}/<key>.txt is not live yet (HTTP {k.status_code}): set INDEXNOW_KEY "
                  "in the Vercel project and redeploy first")
            return 1
        urls = locs(f"{indexnow.SITE}/sitemap.xml", http)
    print(f"{len(urls)} URLs in the sitemap")
    if args.dry_run:
        return 0
    out = indexnow.submit(urls)
    print(out)
    return 0 if not out.get("failed") and out.get("submitted") else 1


if __name__ == "__main__":
    raise SystemExit(main())
