"""Mutation fuzzing (milestone M8).

Converts mutated copies of dev corpus files, each in a child process with a
4 GiB address-space limit and a 60 second deadline. The bytes go to the
child on stdin; nothing is written to disk.

Outcomes: ok; an allowed error (reportpdf.Error and its subclasses, 5.4);
another Python exception (a defect); a crash of the child (counted, as
PDFium is native code); a timeout.

Usage: python tools/fuzz.py [--runs 2000] [--seed 1] [--jobs 5] [--out scores/fuzz.json]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import resource
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import ROOT, SCORES, manifest, pdf_path  # noqa: E402

ADDRESS_LIMIT = 4 * 1024**3
DEADLINE = 60

CHILD = r"""
import sys, traceback
import reportpdf
data = sys.stdin.buffer.read()
try:
    document = reportpdf.convert(data)
    document.markdown()
    document.to_json()
except reportpdf.Error as exc:
    print(type(exc).__name__)
    sys.exit(3)
except Exception as exc:
    frames = traceback.extract_tb(exc.__traceback__)
    where = [f"{Path(f.filename).name}:{f.lineno}" for f in frames[-3:]]
    print(type(exc).__name__, " ".join(where))
    sys.exit(4)
""".replace("Path(f.filename).name", "f.filename.rsplit('/', 1)[-1]")


def mutate(data: bytes, rng: random.Random) -> bytes:
    """One random mutation: flips, truncation, a deleted, duplicated or
    random span. Several may be stacked."""
    out = bytearray(data)
    for _ in range(rng.randint(1, 3)):
        kind = rng.choice(["flip", "flips", "truncate", "delete", "duplicate", "random", "zero"])
        n = len(out)
        if n < 16:
            break
        a = rng.randrange(n)
        span = rng.randint(1, max(1, min(4096, n // 10)))
        b = min(n, a + span)
        if kind == "flip":
            out[a] ^= 1 << rng.randrange(8)
        elif kind == "flips":
            for _ in range(rng.randint(2, 64)):
                k = rng.randrange(n)
                out[k] = rng.randrange(256)
        elif kind == "truncate":
            del out[rng.randint(n // 4, n - 1) :]
        elif kind == "delete":
            del out[a:b]
        elif kind == "duplicate":
            out[a:a] = out[a:b]
        elif kind == "random":
            out[a:b] = bytes(rng.randrange(256) for _ in range(b - a))
        elif kind == "zero":
            out[a:b] = bytes(b - a)
    return bytes(out)


def _limit() -> None:
    try:
        resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_LIMIT, ADDRESS_LIMIT))
    except (ValueError, OSError):
        pass


def run_one(data: bytes) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    try:
        proc = subprocess.run(
            [sys.executable, "-c", CHILD],
            input=data,
            capture_output=True,
            timeout=DEADLINE,
            preexec_fn=_limit,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"outcome": "timeout"}
    detail = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode == 0:
        return {"outcome": "ok"}
    if proc.returncode == 3:
        return {"outcome": "allowed_error", "detail": detail}
    if proc.returncode == 4:
        return {"outcome": "exception", "detail": detail}
    return {"outcome": "crash", "detail": f"exit {proc.returncode}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--out", default=str(SCORES / "fuzz.json"))
    args = parser.parse_args()
    names = [d["name"] for d in manifest() if d["split"] == "dev"]
    sources = {n: pdf_path(n).read_bytes() for n in names}
    rng = random.Random(args.seed)
    plan = []
    for k in range(args.runs):
        name = rng.choice(names)
        seed = rng.randrange(2**32)
        plan.append((k, name, seed))

    def work(item):
        k, name, seed = item
        data = mutate(sources[name], random.Random(seed))
        result = run_one(data)
        result.update({"run": k, "source": name, "seed": seed})
        return result

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(work, plan))
    outcomes = Counter(r["outcome"] for r in results)
    allowed = Counter(r.get("detail") for r in results if r["outcome"] == "allowed_error")
    report = {
        "runs": args.runs,
        "seed": args.seed,
        "outcomes": dict(outcomes),
        "allowed_errors": dict(allowed),
        "defects": [r for r in results if r["outcome"] in ("exception", "timeout")],
        "crashes": [r for r in results if r["outcome"] == "crash"],
    }
    Path(args.out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: report[k] for k in ("runs", "outcomes", "allowed_errors")}, indent=1))
    for r in report["defects"][:20]:
        print("DEFECT", r)
    return 1 if report["defects"] else 0


if __name__ == "__main__":
    sys.exit(main())
