"""Every installed distribution has a permissive licence (spec section 3)."""

from __future__ import annotations

import re
from importlib import metadata

ALLOWED = (
    "MIT",
    "MIT-CMU",
    "BSD",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "Apache Software License",
    "Apache License 2.0",
    "HPND",
    "Historical Permission Notice and Disclaimer (HPND)",
    "ISC",
    "ISC License (ISCL)",
    "PSF",
    "PSF-2.0",
    "Python Software Foundation License",
    "MIT License",
    "BSD License",
)
FORBIDDEN = re.compile(r"\b(A?GPL|LGPL|GNU)\b", re.I)


def licence_terms(dist: metadata.Distribution) -> list[str]:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return [t for t in re.split(r"\s+(?:OR|AND|WITH)\s+|[()]", expression) if t.strip()]
    terms = []
    for classifier in meta.get_all("Classifier") or []:
        if classifier.startswith("License :: OSI Approved :: "):
            terms.append(classifier.rsplit(" :: ", 1)[1])
    if not terms and meta.get("License"):
        terms.append(meta["License"].strip().splitlines()[0])
    return terms


def test_installed_licences_are_permissive():
    bad = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        terms = licence_terms(dist)
        text = " ".join(terms)
        if not terms or FORBIDDEN.search(text):
            bad[name] = terms
            continue
        expression = dist.metadata.get("License-Expression") or ""
        allowed = [any(t.strip().startswith(a) for a in ALLOWED) for t in terms]
        ok = any(allowed) if " OR " in expression else all(allowed)
        if not ok:
            bad[name] = terms
    assert not bad, f"licences outside the allowed list: {bad}"
