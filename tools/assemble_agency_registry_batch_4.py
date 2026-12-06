"""Assemble Federal Register batch 4 for the Agency Registry View 1.7 (REF-084): candidates, never assertions.

The gov-bodies lane's G2 owner round (2026-12-05, OWNER-BATCH C1-C5) decided
these items; this tool builds the content those decisions bind to, from the
August Federal Register roster alone (every original and result is in it):

* OTS (FR 489) divided among the Board of Governors (FR 188), OCC (80), FDIC
  (164) and the Bureau of Consumer Financial Protection (573), dated by its
  abolition, 2011-10-19 (Dodd-Frank secs. 311-313, 1061; 82 FR 47083);
* NCLIS (FR 320) into the existing IMLS (FR 591), 2010-12-22 (Pub. L. 111-340
  sec. 401);
* TDPOB (FR 488) into the Treasury (FR 497), scoped to its Refcorp duties,
  1998-10-28 (Pub. L. 105-216 sec. 14; 63 FR 57236).

Every result row names the functions it took. A one-to-one event with no
functions reads downstream as a rename, which would fold NCLIS into IMLS; each
of these is a transfer into a body that already existed. The decided
non-events (C1/C2 terminations and re-parentings, the held and dropped rows)
are recorded in ``HELD`` and emit nothing; three of the terminations become
``agency_history`` facts instead (resources/agency_history/2026-12-05.json).

The owner's answers live in plans/agency-registry-batch-4-decisions.json,
which this tool only reads through ``load_decisions``. ``--check`` re-derives
the candidates JSON byte for byte. Evidence is retained under
research/evidence/agency-registry-batch-4-2026-12-05/ (manifest.json pins every
file; the Homeowners Protection Act and 77 FR 23250 stay batch 3's copies).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from refspec.atlas import agency_projection
from refspec.atlas import v3_registry_alignments_entity as entity_alignments

try:
    from tools import analyze_agency_roster_identifiers as census
    from tools import assemble_agency_registry_batch_1 as batch1
    from tools import assemble_agency_registry_batch_3 as batch3
except ImportError:  # Direct execution places tools/ on sys.path.
    import analyze_agency_roster_identifiers as census
    import assemble_agency_registry_batch_1 as batch1
    import assemble_agency_registry_batch_3 as batch3

Rejected = batch1.Rejected
SuccessionEvent = batch1.SuccessionEvent
SuccessorRow = batch1.SuccessorRow
_govinfo = batch1._govinfo

SCHEMA_VERSION = "refspec-agency-registry-batch-4-candidates/1"
REPORT_JSON = Path(entity_alignments.AGENCY_REGISTRY_BATCH_4_CANDIDATES_PATH)
DECISIONS_JSON = Path(entity_alignments.AGENCY_REGISTRY_BATCH_4_DECISIONS_PATH)
EVIDENCE_MANIFEST = Path("research/evidence/agency-registry-batch-4-2026-12-05/manifest.json")

_DF_URL = "https://www.govinfo.gov/content/pkg/STATUTE-124/pdf/STATUTE-124-Pg1376.pdf"
_DF_312 = _govinfo(
    "124 Stat. 1521-1522, Pub. L. 111-203 sec. 312", _DF_URL,
    "Sec. 312(a): the section takes effect on the transfer date. (b)(1)(A) transfers to the Board of Governors all OTS "
    "functions relating to the supervision of savings and loan holding companies and their non-depository "
    "subsidiaries, and the related rulemaking authority; (b)(2)(A) the HOLA sec. 11 and 5(q) rulemaking; (b)(2)(B) "
    "to OCC all functions relating to Federal savings associations and all rulemaking relating to savings "
    "associations; (b)(2)(C) to the Corporation all functions relating to State savings associations.",
)
_DF_1061 = _govinfo(
    "124 Stat. 2036, Pub. L. 111-203 sec. 1061(b)(3)", _DF_URL,
    "'All consumer financial protection functions of the Director of the Office of Thrift Supervision are "
    "transferred to the Bureau.'",
)
OTS = SuccessionEvent(
    (489,),
    "2011-10-19",
    (
        "Dodd-Frank sec. 313 abolishes OTS 90 days after the transfer date, and sec. 311(a) sets the transfer date one "
        "year after enactment (2011-07-21). Treasury states 'abolished effective October 19, 2011' (82 FR 47083). The "
        "functions moved on the transfer date; REF-072 carries one date per event, and abolition is used as for ACDA."
    ),
    (
        SuccessorRow(
            188,
            (
                "OTS functions relating to savings and loan holding companies and their non-depository subsidiaries, "
                "and the related rulemaking authority, transferred to the Board of Governors (sec. 312(b)(1)); also "
                "the HOLA sec. 11 and 5(q) rulemaking (sec. 312(b)(2)(A))."
            ),
            (_DF_312,),
            (
                "The Dodd-Frank Act moved the Office of Thrift Supervision's holding-company functions to the Board of "
                "Governors; the Federal Reserve System (FR 188) is the roster's only Federal Reserve record, the "
                "recipient named as for ACDA to State."
            ),
            Rejected(
                "FRS took the whole of OTS.",
                "Sec. 312(b)(2)(B)-(C) send the savings-association functions to OCC and FDIC.",
            ),
        ),
        SuccessorRow(
            80,
            (
                "All OTS functions relating to Federal savings associations and all OTS rulemaking authority relating "
                "to savings associations (sec. 312(b)(2)(B))."
            ),
            (_DF_312,),
            "The Dodd-Frank Act moved the Federal savings association functions of OTS to the Comptroller of the Currency (FR 80).",
            Rejected(
                "OCC took the whole of OTS.",
                "The holding-company functions go to the Board, the State savings associations to FDIC, and the "
                "consumer functions to the Bureau.",
            ),
        ),
        SuccessorRow(
            164,
            "All OTS functions relating to State savings associations (sec. 312(b)(2)(C)).",
            (_DF_312,),
            "The Dodd-Frank Act moved the State savings association functions of OTS to the Federal Deposit Insurance Corporation (FR 164).",
            Rejected(
                "FDIC took the whole of OTS.",
                "The holding-company functions go to the Board, the Federal savings associations to OCC, and the "
                "consumer functions to the Bureau.",
            ),
        ),
        SuccessorRow(
            573,
            "All consumer financial protection functions of the Director of OTS (sec. 1061(b)(3)(A)).",
            (_DF_1061,),
            "The Dodd-Frank Act moved the consumer financial protection functions of the Director of OTS to the Consumer Financial Protection Bureau (FR 573).",
            Rejected(
                "Leave CFPB out as a consumer-only recipient.",
                "Sec. 1061(b)(3) is a statutory transfer of named functions, as RITA's research leg was.",
            ),
        ),
    ),
    date_alternatives=(
        ("2011-07-21", "the transfer date (sec. 311(a); 76 FR 43550), when the functions moved"),
    ),
    owner_note="G2 owner round 2026-12-05 (OWNER-BATCH C4): accepted as one four-successor event dated 2011-10-19.",
)
# Event-level records beyond the rows' own: the abolition section and the two Register statements of the dates.
OTS_EVENT_RECORDS = (
    _govinfo(
        "124 Stat. 1520-1523, Pub. L. 111-203 secs. 311-313", _DF_URL,
        "Sec. 311(a): the transfer date is 1 year after enactment. Sec. 313: 'Effective 90 days after the transfer "
        "date, the Office of Thrift Supervision and the position of Director of the Office of Thrift Supervision are "
        "abolished.'",
    ),
    _govinfo(
        "82 FR 47083 (2017-10-11), FR Doc 2017-21904",
        "https://www.govinfo.gov/content/pkg/FR-2017-10-11/pdf/2017-21904.pdf",
        "'The OTS, a Bureau of the Department of the Treasury, was abolished effective October 19, 2011, and its "
        "rulemaking authority and operative rules were transferred to other agencies.'",
        "frDocument",
    ),
    _govinfo(
        "76 FR 43549 (2011-07-21), FR Doc 2011-18231",
        "https://www.govinfo.gov/content/pkg/FR-2011-07-21/pdf/2011-18231.pdf",
        "OCC final rule, at 43550: 'The transfer date is one year after the date of enactment of the Dodd-Frank Act, "
        "July 21, 2011. The Dodd-Frank Act also abolishes the OTS ninety days after the transfer date.'",
        "frDocument",
    ),
)

NCLIS = batch1._single(
    320, "2010-12-22",
    (
        "Enactment of the Museum and Library Services Act of 2010, Pub. L. 111-340 (approved December 22, 2010). Sec. "
        "401(c) transfers the personnel and assets 'upon the date of enactment'."
    ),
    591,
    (
        "The functions NCLIS exercised before enactment, transferred to IMLS by sec. 401(b), with its personnel, "
        "assets and unexpended funds (sec. 401(c))."
    ),
    (
        _govinfo(
            "124 Stat. 3604-3605, Pub. L. 111-340 sec. 401",
            "https://www.govinfo.gov/content/pkg/PLAW-111publ340/html/PLAW-111publ340.htm",
            "(a): 'The National Commission on Libraries and Information Science Act (20 U.S.C. 1501 et seq.) is "
            "repealed.' (b): 'The functions that the National Commission on Libraries and Information Science "
            "exercised before the date of enactment of this Act shall be transferred to the Institute of Museum and "
            "Library Services established under section 203 of the Museum and Library Services Act (20 U.S.C. "
            "9102).' Approved December 22, 2010.",
        ),
    ),
    (
        "The Museum and Library Services Act of 2010 repealed the NCLIS Act and transferred the functions of the "
        "National Commission on Libraries and Information Science (FR 320) to the existing Institute of Museum and "
        "Library Services (FR 591)."
    ),
    Rejected(
        "Treat IMLS as NCLIS renamed.",
        "IMLS was 'established under section 203 of the Museum and Library Services Act' before 2010 and received the functions.",
    ),
    note="G2 owner round 2026-12-05 (OWNER-BATCH C5).",
)

TDPOB = batch1._single(
    488, "1998-10-28",
    (
        "Treasury's stated effective date (63 FR 57236: 'will be abolished on October 28, 1998 ... EFFECTIVE DATE: "
        "October 28, 1998'). Sec. 14(a) abolishes the Board 'at the end of the 3-month period beginning on the date of "
        "enactment' (1998-07-29). As for RTC, the agency's stated day, not the first day after."
    ),
    497,
    (
        "Refcorp oversight authority and duties under FHLBA secs. 21A(a)(6)(I) and 21B, transferred to the Secretary "
        "of the Treasury (sec. 14(d)). The Board's liabilities and litigation were not transferred (sec. 14(c)(3)(B))."
    ),
    (
        _govinfo(
            "112 Stat. 908-910, Pub. L. 105-216 sec. 14",
            "https://www.govinfo.gov/content/pkg/STATUTE-112/pdf/STATUTE-112-Pg897.pdf",
            "14(a): 'Effective at the end of the 3-month period beginning on the date of enactment of this Act, the "
            "Thrift Depositor Protection Oversight Board ... is hereby abolished.' 14(c)(3)(B): 'The Secretary of the "
            "Treasury shall not be substituted for the Oversight Board as a party' to any action. 14(d): 'the "
            "authority and duties of the Oversight Board under sections 21A(a)(6)(I) and 21B of the Federal Home Loan "
            "Bank Act are transferred to the Secretary of the Treasury (or the designee of the Secretary).' Retained "
            "by batch 3.",
        ),
        _govinfo(
            "63 FR 57236 (1998-10-27), FR Doc 98-28681",
            "https://www.govinfo.gov/content/pkg/FR-1998-10-27/pdf/98-28681.pdf",
            "'the Thrift Depositor Protection Oversight Board (the Board) will be abolished on October 28, 1998. On "
            "that date authority of the Board related to the Resolution Funding Corporation (Refcorp) is transferred "
            "to the Secretary of the Treasury.' EFFECTIVE DATE: October 28, 1998.",
            "frDocument",
        ),
    ),
    (
        "The Homeowners Protection Act of 1998 abolished the Thrift Depositor Protection Oversight Board (FR 488) and "
        "vested its Refcorp duties in the Secretary of the Treasury. FR 497 names the recipient department, as for "
        "ACDA to State."
    ),
    Rejected(
        "Emit nothing because the successor is a department.",
        "Owner precedent ACDA->State (2026-11-30) and G2 decision C3.",
    ),
    alternatives=(
        ("1998-10-29", "the first day after the 3-month period (GOV-A)"),
        ("1998-07-29", "enactment; GovMan's date"),
    ),
    note="G2 owner round 2026-12-05 (OWNER-BATCH C3): accepted, scoped to Refcorp duties, dated 1998-10-28.",
)
EVENTS = (OTS, NCLIS, TDPOB)

# ---------------------------------------------------------------------------
# Decided non-events (OWNER-BATCH C1/C2, G2-Q3): nothing here is emitted. REF-072 events need a result, and the
# release refuses a not-a-succession answer, so these are held with the decision in the reason, as batch 3 did.
# ---------------------------------------------------------------------------
_C1_DROPPED = "owner G2 C1 2026-12-05: dropped; no acceptable primary record"
_C1_HELD = "owner G2 C1 2026-12-05: held; GovMan date contradicted, no closing record"
HELD = (
    {
        "fr_id": 8,
        "reason": "owner G2 C2 2026-12-05: not-a-succession (re-parenting; AoA continues inside ACL); the optional reparent fact is not recorded: the history file has no reparent kind",
        "proposed_date": "2012-04-18",
        "record": "77 FR 23251",
    },
    {"fr_id": 50, "reason": _C1_DROPPED, "proposed_date": None, "record": None},
    {"fr_id": 70, "reason": _C1_DROPPED, "proposed_date": None, "record": None},
    {"fr_id": 252, "reason": _C1_HELD, "proposed_date": None, "record": "GovMan 2025-12-31 (date contradicted)"},
    *(row for row in batch3.HELD if row["fr_id"] == 317),  # carried unchanged: no owner allocation yet (GB7 B4)
    {"fr_id": 341, "reason": _C1_DROPPED, "proposed_date": None, "record": None},
    {"fr_id": 348, "reason": _C1_HELD, "proposed_date": None, "record": "GovMan 2025-12-31 (date contradicted)"},
    {"fr_id": 391, "reason": _C1_DROPPED, "proposed_date": None, "record": None},
    {
        "fr_id": 400,
        "reason": "owner G2 C1 2026-12-05: termination, not a succession; agency_history termination fact",
        "proposed_date": "2004-10-01",
        "record": "118 Stat. 1140 (Pub. L. 108-309 sec. 121)",
    },
    {
        "fr_id": 484,
        "reason": "owner G2 C2 2026-12-05: not-a-succession (NIST was TA's component); agency_history termination fact",
        "proposed_date": "2007-08-09",
        "record": "121 Stat. 586 (Pub. L. 110-69 sec. 3002(a))",
    },
    {
        "fr_id": 496,
        "reason": "owner G2 C1 2026-12-05: termination, not a succession; agency_history termination fact",
        "proposed_date": "1996-10-11",
        "record": "110 Stat. 3407 (Pub. L. 104-288 sec. 9)",
    },
    {"fr_id": 549, "reason": _C1_DROPPED, "proposed_date": None, "record": None},
    {"fr_id": 582, "reason": _C1_HELD, "proposed_date": None, "record": "GovMan 2025-12-31 (date contradicted)"},
)


def assemble(root: Path) -> dict[str, Any]:
    """The batch's report from the August Federal Register roster alone, and the digests that bind decisions."""

    august = {release.key: release for release in census.load_five_agency_rosters(root)}
    fr = august[batch1.FR]
    rosters = {batch1.FR: batch1._Roster(fr, {r.iri: r for r in fr.resources}, agency_projection.parent_by_subject(fr))}
    candidates, events = batch1._succession_candidates(rosters, EVENTS)
    for event in events:
        if event["event_id"] == "event:fr489":
            event["public_records"].extend(record.to_dict() for record in OTS_EVENT_RECORDS)
            members = [row for row in candidates if row["event_id"] == "event:fr489"]
            event["content_digest"] = batch1.content_digest(event, members)
        batch1._require(
            any(record["kind"] in entity_alignments.DATED_PUBLIC_RECORD_KINDS for record in event["public_records"]),
            f"{event['event_id']} rests on no dated public record the release admits",
        )
    batch1._require(
        all(row["functions_taken"] for row in candidates),
        "a batch 4 result names no functions: downstream it would read as a rename",
    )
    manifest = root / EVIDENCE_MANIFEST
    pinned = json.loads(manifest.read_text())
    for item in pinned["retained"]:
        batch1._require(
            batch1._file_digest(manifest.parent / item["file"]) == item["sha256"], f"{item['file']} differs from its manifest pin"
        )
    for item in pinned["retained_by_batch_3"]:
        batch1._require(batch1._file_digest(root / item["retained_by"]) == item["sha256"], f"{item['retained_by']} differs from its pin")
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "owner_reviewer_iri": batch1.OWNER_REVIEWER_IRI,
        "decision_record": entity_alignments.AGENCY_REGISTRY_BATCH_4_DECISION_RECORD,
        "candidates": sorted(candidates, key=lambda row: row["candidate_id"]),
        "events": sorted(events, key=lambda event: event["event_id"]),
        "non_emissions": [],
        "no_fr_bridge": [],
        "held": list(HELD),
        "candidates_digest_covers": list(entity_alignments.CANDIDATES_DIGEST_COVERS),
        "inputs": {
            "roster_releases": {batch1.FR: fr.source_release_digest},
            "evidence_manifest": {"path": EVIDENCE_MANIFEST.as_posix(), "sha256": batch1._file_digest(manifest)},
        },
    }
    report["candidates_digest"] = batch1._digest({key: report[key] for key in entity_alignments.CANDIDATES_DIGEST_COVERS})
    report["digest"] = batch1._digest(report)
    return report


def write_or_check(root: Path, *, write: bool) -> list[str]:
    """Write the candidates JSON, or name it when missing or drifted; the decisions file is only read."""

    report = assemble(root)
    entity_alignments.load_decisions(root / DECISIONS_JSON, report)  # refuses an unknown id or malformed decision
    payload = batch1._canonical_json_bytes(report) + b"\n"
    path = root / REPORT_JSON
    if write:
        path.write_bytes(payload)
        return []
    return [] if path.is_file() and path.read_bytes() == payload else [str(REPORT_JSON)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when the committed candidates JSON drifts")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    problems = write_or_check(root, write=not args.check)
    if problems:
        raise SystemExit(f"stale: {', '.join(problems)}; run tools/assemble_agency_registry_batch_4.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
