"""Write the G2 termination facts (REF-084) and the reviewed claims they cite, digests through canonical_digest.

An agency_history fact's ``reviewedClaim`` is ``canonical_digest`` of the claim
record the owner reviewed, less its own ``claim_digest`` key: the 2026-11-30
facts' nine digests reproduce that way from the owner-review drafts, which were
never committed. The 2026-12-05 claims are committed beside their retained
sources (research/evidence/agency-registry-batch-4-2026-12-05/termination-claims.json),
so each digest re-derives from bytes in this repository, and every quoted
passage is found in the retained source it cites. ``--check`` re-derives both
files byte for byte.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

from refspec.atlas.v3_source_data import canonical_digest

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("research/evidence/agency-registry-batch-4-2026-12-05")
CLAIMS = EVIDENCE / "termination-claims.json"
FACTS = Path("src/refspec/resources/agency_history/2026-12-05.json")
DECISION = "OWNER-BATCH G2 2026-12-05 (C1, C2; G2-Q3 approves kind termination)"

#: (FR id, name, date, retained file, locator, passage as printed, scope, owner item, optional (context file, passage))
TERMINATIONS = (
    (
        400, "Panama Canal Commission", "2004-10-01", "STATUTE-118-Pg1137.pdf", "118 Stat. 1140 (PDF p. 4)",
        (
            "The Panama Canal Commission and the Office of Transition Administration (described in section 3504 of "
            "Public Law 106– 65) shall terminate on October 1, 2004."
        ),
        (
            "Panama Canal Act of 1979 sec. 1302(e)(1) (22 U.S.C. 3712), as added by Pub. L. 108-309 sec. 121: the "
            "Commission 'shall terminate on October 1, 2004'; the Revolving Fund passes to GSA to pay its liabilities, "
            "not as a successor (sec. 1302(e)(2))."
        ),
        "C1", None,
    ),
    (
        496, "Travel and Tourism Administration", "1996-10-11", "STATUTE-110-Pg3402.pdf", "110 Stat. 3407 (PDF p. 6)",
        (
            "Sections 202, 203, 204, 205, 206, 301, 303, 304, 305, 306, and 307 of the International Travel Act of 1961 "
            "(22 U.S.C 2123, 2123a-2123d, 2124, 2124b, and 2126-2129) are repealed."
        ),
        (
            "Pub. L. 104-288 sec. 9 repeals the USTTA provisions of the International Travel Act of 1961 (approved "
            "October 11, 1996); the Act has no effective-date section, so the repeal takes effect on enactment. The "
            "Register's record 496 describes ITA's Office of Travel & Tourism Industries, a roster oddity left to the "
            "alias round."
        ),
        "C1", None,
    ),
    (
        484, "Technology Administration", "2007-08-09", "STATUTE-121-Pg572.pdf", "121 Stat. 586 (PDF p. 15)",
        "(1) by striking subsections (a) through (e);",
        (
            "Pub. L. 110-69 sec. 3002(a)(1) strikes 15 U.S.C. 3704(a)-(e), which established the Technology "
            "Administration (approved August 9, 2007; the Act's one effective-date clause, sec. 8008(c), does not reach "
            "sec. 3002). NIST was its component and now reports to the Secretary (sec. 3002(c)(2)(B)); sec. 3002(b) "
            "keeps NIST and NTIS."
        ),
        "C2", ("USCODE-2006-title15-chap63-sec3704.htm",
               "There is established in the Department of Commerce a Technology Administration"),
    ),
)


def _text(path: Path) -> str:
    """The retained source's words, whitespace-collapsed: pdftotext for a PDF, tags stripped for HTML."""

    if path.suffix == ".pdf":
        raw = subprocess.run(["pdftotext", str(path), "-"], check=True, capture_output=True, text=True).stdout
    else:
        raw = html.unescape(re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8")))
    return re.sub(r"\s+", " ", raw)


def _source(manifest: dict, file: str, passage: str, locator: str) -> dict:
    (item,) = (item for item in manifest["retained"] if item["file"] == file)
    path = ROOT / EVIDENCE / file
    digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != item["sha256"]:
        raise ValueError(f"{file} differs from its manifest pin")
    if re.sub(r"\s+", " ", passage) not in _text(path):
        raise ValueError(f"{file} does not contain the quoted passage {passage[:60]!r}")
    return {"source_record_id": item["url"], "source_locator": item["url"], "source_digest": digest,
            "native_payload": {"locator": locator, "text": passage}}


def build() -> tuple[bytes, bytes]:
    manifest = json.loads((ROOT / EVIDENCE / "manifest.json").read_text())
    claims, facts = [], []
    for fr_id, name, effective, file, locator, passage, scope, item, context in TERMINATIONS:
        claim = {
            "kind": "termination",
            "origin": {"fr_id": fr_id, "resource_iri": f"urn:ref:federal-register-agency:{fr_id}", "name": name},
            "effective": effective,
            "recipient": None,
            "scope": scope,
            "source": _source(manifest, file, passage, locator),
            "decision": f"{DECISION}: {item} -- termination, not a succession; recorded as a termination fact",
        }
        if context is not None:
            claim["context"] = _source(manifest, context[0], context[1], "15 U.S.C. 3704(a) (2006 ed.)")
        claim["claim_digest"] = canonical_digest(claim)
        claims.append(claim)
        fact = {
            "agency": fr_id,
            "kind": "termination",
            "effective": effective,
            "scope": scope,
            "recipient": None,
            "source": {"url": claim["source"]["source_locator"], "sha256": claim["source"]["source_digest"]},
            "reviewedClaim": claim["claim_digest"],
        }
        if context is not None:
            fact["contextSource"] = {"url": claim["context"]["source_locator"], "sha256": claim["context"]["source_digest"]}
        facts.append(fact)
    dump = lambda value: (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")  # noqa: E731
    return dump({"format": "refspec-agency-history-claims/1", "claims": claims}), dump({"reviewedOn": "2026-12-05", "facts": facts})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when either committed file drifts")
    args = parser.parse_args(argv)
    stale = []
    for path, payload in zip((CLAIMS, FACTS), build(), strict=True):
        if args.check:
            if not (ROOT / path).is_file() or (ROOT / path).read_bytes() != payload:
                stale.append(str(path))
        else:
            (ROOT / path).write_bytes(payload)
    if stale:
        raise SystemExit(f"stale: {', '.join(stale)}; run tools/record_agency_history_terminations.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
