"""Fetch the evaluation corpus listed in corpus/manifest.toml into corpus/pdf/.

Each file is verified by SHA-256. A mismatch is reported, not fixed; the
manifest records the hash the owner agreed to (spec appendix A).

Usage: python tools/fetch_corpus.py [--only NAME ...] [--update-hashes]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "corpus" / "manifest.toml"
PDF_DIR = ROOT / "corpus" / "pdf"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) reportpdf-corpus-fetcher"


def load_manifest() -> list[dict]:
    with MANIFEST.open("rb") as handle:
        return tomllib.load(handle)["document"]


def split_for(sha256: str, seed: bool) -> str:
    """The original split rule of spec 9.1 (held out when the first byte of
    the hash is under 0x55). Kept for reference: since 2026-11-11 the split
    is assigned per document in the manifest."""
    if seed:
        return "dev"
    return "held_out" if int(sha256[:2], 16) < 0x55 else "dev"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args(argv)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    bad = 0
    for entry in load_manifest():
        name = entry["name"]
        if args.only and name not in args.only:
            continue
        target = PDF_DIR / f"{name}.pdf"
        if target.exists():
            data = target.read_bytes()
        else:
            try:
                data = fetch(entry["url"])
            except Exception as exc:  # noqa: BLE001 - report and continue
                print(f"FAIL {name}: {exc}")
                bad += 1
                continue
            target.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"]:
            print(f"HASH {name}: manifest {entry['sha256']} actual {digest}")
            bad += 1
        else:
            print(f"ok   {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
