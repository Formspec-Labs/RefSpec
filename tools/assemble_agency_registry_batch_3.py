"""Assemble Federal Register batch 3 for the Agency Registry View 1.6 (REF-083): candidates, never assertions.

The gov-bodies lane's G1 owner round (2026-12-04) decided these items; this
tool builds the content those decisions bind to, from the pinned rosters alone:

* two ``sameEntityAs`` bridges from the refreshed Federal Register roster
  (2026-12-05) to the refreshed regulations.gov roster: FR 627 Marine
  Minerals Administration to ``MMA`` (REF-038's one ``MMA`` abstention, which
  stays in REF-038's release as history) and FR 2 Administration Office to
  ``OA`` (new on regulations.gov since August). Each also shares a document
  across the two publishers;
* the MMA merger, BOEM 575 and BSEE 576 into MMA 627, dated 2026-07-10 by
  Secretarial Order 3451, read from the refreshed roster (627 is not in the
  August one). BOEM and BSEE stay open: SO 3451 sec. 5 keeps their operational
  authority through a transition the Register still records as ongoing, so the
  event closes no roster record;
* nine of GA5's twelve ready GovMan successions, approved as a category and
  read from the August roster. Three are held for the G2 round (``HELD``):
  the Fiscal Commission termination (no result), AoA into ACL (a
  re-parenting; AoA continues inside ACL) and TDPOB (GOV-C corrected its date
  to 1998-10-28 and its scope to the Refcorp duties).

The owner's answers live in plans/agency-registry-batch-3-decisions.json,
which this tool only reads through ``load_decisions``. ``--check`` re-derives
the candidates JSON byte for byte. Evidence is retained under
research/evidence/agency-registry-batch-3-2026-12-05/ (manifest.json pins every
file; three whole public laws are pinned by digest, not committed).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from refspec.atlas import agency_projection
from refspec.atlas import v3_registry_alignments_entity as entity_alignments
from refspec.atlas.v3_registry_rosters import load_agency_roster_refresh

try:
    from tools import analyze_agency_roster_identifiers as census
    from tools import assemble_agency_registry_batch_1 as batch1
except ImportError:  # Direct execution places tools/ on sys.path.
    import analyze_agency_roster_identifiers as census
    import assemble_agency_registry_batch_1 as batch1

PublicRecord = batch1.PublicRecord
Rejected = batch1.Rejected
SuccessionEvent = batch1.SuccessionEvent
SuccessorRow = batch1.SuccessorRow

SCHEMA_VERSION = "refspec-agency-registry-batch-3-candidates/1"
REPORT_JSON = Path(entity_alignments.AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH)
DECISIONS_JSON = Path(entity_alignments.AGENCY_REGISTRY_BATCH_3_DECISIONS_PATH)
EVIDENCE_MANIFEST = Path("research/evidence/agency-registry-batch-3-2026-12-05/manifest.json")
FR_REFRESH = agency_projection.FR_REFRESH_RELEASE_KEY
REGS_REFRESH = agency_projection.REGULATIONS_GOV_REFRESH_RELEASE_KEY

# ---------------------------------------------------------------------------
# The two bridges (G1 decision D2).
# ---------------------------------------------------------------------------
BRIDGES = (
    (
        627,
        "MMA",
        "exactPublisherNameEquality",
        (
            "The Federal Register's 'Marine Minerals Administration' (FR 627, parent Interior Department, short name "
            "MMA) and regulations.gov's 'Marine Minerals Administration' (MMA, parent DOI) are the same bureau: the "
            "names are equal and both rosters file it under Interior. Both publishers also file one document: "
            "regulations.gov MMA-2026-0133-0001 carries frDocNum 2026-23227, which the Register tags with agency "
            "627 alone. REF-038 abstained on MMA because its August census held no counterpart; FR 627 appears in "
            "the 2026-12-05 roster."
        ),
        Rejected(
            "Keep REF-038's MMA abstention and leave MMA unbridged.",
            "The abstention named no counterpart in the August rosters; the refreshed Register roster holds one with "
            "the same name, parent and a shared document.",
        ),
    ),
    (
        2,
        "OA",
        "obviousPublisherNameVariant",
        (
            "The Federal Register's 'Administration Office, Executive Office of the President' (FR 2, short name OA, "
            "parent Executive Office of the President) is regulations.gov's 'Office of Administration' (OA, parent "
            "EOP), new on regulations.gov since August: the Register's inverted heading plus its parent, under the "
            "same parent. Both publishers also file one document: regulations.gov OA-2026-0001-0003 carries "
            "frDocNum 2026-21236, which the Register tags with agency 2 alone under docket OA-2026-0001."
        ),
        Rejected(
            "Bridge OA on the short-name equality FR 2 OA = regulations.gov OA alone.",
            "REF-038 admits an acronym pair only as an adjudicated E4 decision; this one rests on the name, the "
            "parent and the shared document, not the acronym.",
        ),
    ),
)

# ---------------------------------------------------------------------------
# The MMA merger (G1 decision D3), read from the refreshed roster.
# ---------------------------------------------------------------------------
SO_3451 = PublicRecord(
    "secretarialOrder",
    "Secretary of the Interior Order No. 3451, Marine Minerals Administration (signed July 10, 2026)",
    "https://www.doi.gov/sites/default/files/document_secretarys_orders/so-marine-minerals-administration_final_508.pdf",
    (
        "Reunifies BOEM and BSEE 'into a single Bureau--the Marine Minerals Administration'; sec. 4(b) combines "
        "and vests all their functions, personnel, assets, obligations, authorities and responsibilities in MMA; "
        "sec. 4(c) leaves ONRR unaffected; sec. 5 phases the transition, BOEM and BSEE keeping operational "
        "authority until the MMA Director provides otherwise; sec. 10 'effective immediately'; date stamp JUL 10 "
        "2026. Authority: Reorganization Plan No. 3 of 1950, secs. 2 and 5. Retained as so-3451.pdf, read as pixels "
        "(pages 1 and 4)."
    ),
)
FR_2026_20767 = PublicRecord(
    "frDocument",
    "91 FR 64675 (2026-10-09), FR Doc 2026-20767, the first Register document citing SO 3451",
    "https://www.federalregister.gov/documents/2026/10/09/2026-20767/notice-of-availability-of-the-proposed-notice-of-sale-for-gulf-of-america-outer-continental-shelf",
    (
        "'Secretary's Order 3451 established the Marine Minerals Administration (MMA) and incorporated the "
        "authorities and function of the former BOEM and Bureau of Safety and Environmental Enforcement (BSEE) "
        "into the MMA'; signed by the Acting Director, Marine Minerals Administration, yet tagged BOEM (575) by "
        "the Register."
    ),
)
FR_2026_23227 = PublicRecord(
    "frDocument",
    "91 FR 73616 (2026-11-16), FR Doc 2026-23227, the first Register document tagged FR 627",
    "https://www.federalregister.gov/documents/2026/11/16/2026-23227/notice-on-outer-continental-shelf-oil-and-gas-lease-sales",
    (
        "'Secretary's Order 3451 established the MMA, which reunified the Bureau of Ocean Energy Management "
        "(BOEM) and the Bureau of Safety and Environmental Enforcement (BSEE), and provided for a transition "
        "period during which the staff of BOEM and BSEE were authorized to retain operational authority ... "
        "That transition period is ongoing.'"
    ),
)
MMA_MERGER = SuccessionEvent(
    (575, 576),
    "2026-07-10",
    (
        "SO 3451's signed date, which is also its stated effective date (sec. 10, 'effective immediately'; date "
        "stamp JUL 10 2026), as for FNS to FNA the date of effect, not the first filing. BOEM and BSEE are not "
        "closed by this event: SO 3451 sec. 5 keeps their operational authority through a transition that 91 FR "
        "73616 calls ongoing, and both still publish (BOEM 15, BSEE 12 Register documents since 2026-07-10)"
    ),
    (
        SuccessorRow(
            627,
            "BOEM's offshore energy and minerals management functions, combined and vested in MMA by SO 3451 sec. 4(b).",
            (SO_3451, FR_2026_20767, FR_2026_23227),
            (
                "SO 3451 reunifies the Ocean Energy Management Bureau (FR 575) with BSEE into the Marine Minerals "
                "Administration (FR 627) and vests all of BOEM's functions in it; the Register's own notices "
                "issued 'under the continuing authority of the former BOEM as now delegated to the MMA'."
            ),
            Rejected(
                "Close BOEM on 2026-07-10.",
                "SO 3451 sec. 5 keeps BOEM's operational authority through the transition; the Register still "
                "files BOEM documents after the order.",
            ),
            original_fr_id=575,
        ),
        SuccessorRow(
            627,
            "BSEE's safety and environmental enforcement functions, combined and vested in MMA by SO 3451 sec. 4(b).",
            (SO_3451, FR_2026_23227),
            (
                "SO 3451 reunifies the Safety and Environmental Enforcement Bureau (FR 576) with BOEM into the "
                "Marine Minerals Administration (FR 627) and vests all of BSEE's functions in it."
            ),
            Rejected(
                "Close BSEE on 2026-07-10.",
                "SO 3451 sec. 5 keeps BSEE's operational authority through the transition; the Register still "
                "files BSEE documents after the order.",
            ),
            original_fr_id=576,
        ),
    ),
    date_alternatives=(
        ("2026-10-09", "the first Register document citing SO 3451 (91 FR 64675), tagged BOEM 575; a filing date"),
        ("2026-11-16", "the first Register document tagged FR 627 (91 FR 73616); a filing date"),
    ),
    owner_note=(
        "Owner G1 decision 2026-12-04: the merger lands dated 2026-07-10 and FR 575 and 576 remain open through "
        "the transition. The chain MMS 289 -> BOEMRE 568 -> {BOEM 575, BSEE 576} -> MMA 627 completes with this "
        "event and the succession-four FR 568 split; ONRR 586 stays separate."
    ),
)


# ---------------------------------------------------------------------------
# Nine GovMan successions (GOV-A GA5 'ready', G1 category approval 2026-12-04, less GOV-C's three), August roster.
# ---------------------------------------------------------------------------
def _govinfo(citation: str, url: str, note: str, kind: str = "statute") -> PublicRecord:
    return PublicRecord(kind, citation, url, note)  # type: ignore[arg-type]


def _single(original: int, effective: str, basis: str, result: int, functions: str | None,
            records: tuple[PublicRecord, ...], reasoning: str, rejected: Rejected,
            alternatives: tuple[tuple[str, str], ...] = (), note: str | None = None) -> SuccessionEvent:
    return SuccessionEvent(
        (original,), effective, basis, (SuccessorRow(result, functions, records, reasoning, rejected),),
        date_alternatives=alternatives,
        owner_note=note or "Approved in the G1 round (2026-12-04) as one of GOV-A's twelve ready GovMan candidates.",
    )


_GOVMAN = "GovMan 2025-12-31, History of Agency Organizational Changes"
GOVMAN_EVENTS = (
    _single(
        289, "2010-06-18",
        "SO 3302's date, as 75 FR 61051 states it; SO 3302 is a Secretarial order and not itself an FR document",
        568, None,
        (_govinfo("75 FR 61051 (2010-10-04), FR Doc 2010-24721", "https://www.govinfo.gov/content/pkg/FR-2010-10-04/pdf/2010-24721.pdf",
                  "Direct final rule reorganizing 30 CFR: records that Secretarial Order 3302 of June 18, 2010 renamed the "
                  "Minerals Management Service the Bureau of Ocean Energy Management, Regulation, and Enforcement.",
                  "frDocument"),),
        f"The Minerals Management Service (FR 289) was renamed the Ocean Energy Management, Regulation, and Enforcement Bureau (FR 568); {_GOVMAN} p. 65 entry 830 agrees.",
        Rejected("Date the rename by 75 FR 61051's publication (2010-10-04).", "That rule records an earlier rename; SO 3302 gives the date."),
    ),
    SuccessionEvent(
        (451,), "2004-11-30",
        "Enactment of the Norman Y. Mineta Research and Special Programs Improvement Act, Pub. L. 108-426 (118 Stat. 2423)",
        (
            SuccessorRow(
                408,
                "RSPA's authority under 49 U.S.C. chapters 51, 57, 61, 601 and 603 (pipeline and hazardous materials safety), transferred by sec. 2(b).",
                (_govinfo("118 Stat. 2424, Pub. L. 108-426 sec. 2", "https://www.govinfo.gov/content/pkg/STATUTE-118/pdf/STATUTE-118-Pg2423.pdf",
                          "Sec. 2 establishes the Pipeline and Hazardous Materials Safety Administration; sec. 2(b) transfers the authority of "
                          "the Research and Special Programs Administration under chapters 51, 57, 61, 601 and 603 of title 49 to its Administrator."),),
                "The Act moved RSPA's pipeline and hazardous-materials safety authority to the new Pipeline and Hazardous Materials Safety Administration (FR 408).",
                Rejected("PHMSA took the whole of RSPA.", "Sec. 4 recasts 49 U.S.C. 112 as the Research and Innovative Technology Administration for RSPA's research functions."),
            ),
            SuccessorRow(
                450,
                "RSPA's research, technology, statistics, education and Volpe Center functions under 49 U.S.C. 112 as sec. 4 recast it.",
                (_govinfo("118 Stat. 2424-2425, Pub. L. 108-426 sec. 4", "https://www.govinfo.gov/content/pkg/STATUTE-118/pdf/STATUTE-118-Pg2423.pdf",
                          "Sec. 4 strikes the heading of 49 U.S.C. 112 and establishes the Research and Innovative Technology Administration "
                          "with research coordination, innovative technology, transportation statistics, education and Volpe Center duties."),),
                "The Act recast RSPA's section of title 49 as the Research and Innovative Technology Administration (FR 450), which took its research functions.",
                Rejected("RITA took the whole of RSPA.", "Sec. 2(b) transfers the safety authority to PHMSA."),
            ),
        ),
        owner_note="Approved in the G1 round (2026-12-04) as one of GOV-A's twelve ready GovMan candidates.",
    ),
    _single(
        175, "2009-07-30",
        "HERA sec. 1311(a): the Board is abolished at the end of the one-year period beginning on enactment (2008-07-30); GovMan gives the enactment date",
        174, None,
        (_govinfo("122 Stat. 2797, Pub. L. 110-289 sec. 1311", "https://www.govinfo.gov/content/pkg/STATUTE-122/pdf/STATUTE-122-Pg2654.pdf",
                  "Sec. 1311(a): 'Effective at the end of the 1-year period beginning on the date of enactment of this Act, the Federal "
                  "Housing Finance Board ... shall be abolished'; its functions pass to the Federal Housing Finance Agency."),),
        "The Federal Housing Finance Board (FR 175) was abolished into the Federal Housing Finance Agency (FR 174).",
        Rejected("Date it 2008-07-30, the enactment GovMan prints.", "The Act delays the abolition one year; G2 holds the date-basis question open."),
        alternatives=(("2008-07-30", "HERA's enactment, the date GovMan prints"),),
    ),
    _single(
        85, "2009-10-01",
        "74 FR 55537 states CSREES's programs and authorities transferred to NIFA on 2009-10-01 under sec. 7511 of Pub. L. 110-246",
        350, None,
        (_govinfo("74 FR 55537 (2009-10-28), FR Doc E9-25854", "https://www.govinfo.gov/content/pkg/FR-2009-10-28/pdf/E9-25854.pdf",
                  "States that all programs and authorities of the Cooperative State Research, Education, and Extension Service "
                  "transferred to the National Institute of Food and Agriculture on October 1, 2009, per sec. 7511 of Pub. L. 110-246.",
                  "frDocument"),),
        "The Cooperative State Research, Education, and Extension Service (FR 85) became the National Institute of Food and Agriculture (FR 350).",
        Rejected("Date it 2009-09-17, Secretary's Memorandum 1062-001.", "The Register's notice states October 1, 2009 as the transfer date."),
    ),
    _single(
        457, "1996-01-30",
        "The effective date stated in 61 FR 2899",
        458, None,
        (_govinfo("61 FR 2899 (1996-01-30), FR Doc 96-1650", "https://www.govinfo.gov/content/pkg/FR-1996-01-30/pdf/96-1650.pdf",
                  "Final rule, 'Agency Name Change': renames the Rural Housing and Community Development Service the Rural Housing Service.",
                  "frDocument"),),
        "The Rural Housing and Community Development Service (FR 457) was renamed the Rural Housing Service (FR 458).",
        Rejected("Treat the two as one organization.", "The Register keeps two records, one per name."),
    ),
    SuccessionEvent(
        (407, 440), "1997-08-05",
        "Enactment of the Balanced Budget Act of 1997 (111 Stat. 251); sec. 4022(c)(2) has the Comptroller General provide for the termination of both commissions, whose date the retained record does not state (G2 date-basis question)",
        (
            SuccessorRow(
                284, "The Physician Payment Review Commission's assets, staff and fund balances, transferred to MedPAC under sec. 4022(c)(2).",
                (_govinfo("111 Stat. 354, Pub. L. 105-33 sec. 4022", "https://www.govinfo.gov/content/pkg/STATUTE-111/pdf/STATUTE-111-Pg251.pdf",
                          "Sec. 4022(c)(2): the Comptroller General 'shall provide for the termination of the ProPAC and the PPRC' and, to the "
                          "extent feasible, 'for the transfer to the MedPAC of assets and staff'; fund balances are available to MedPAC."),),
                "The Physician Payment Review Commission (FR 407) was terminated into the Medicare Payment Advisory Commission (FR 284).",
                Rejected("Date the merger by the termination GAO set.", "The retained record does not state that date; G2 holds it."),
                original_fr_id=407,
            ),
            SuccessorRow(
                284, "The Prospective Payment Assessment Commission's assets, staff and fund balances, transferred to MedPAC under sec. 4022(c)(2).",
                (_govinfo("111 Stat. 354, Pub. L. 105-33 sec. 4022", "https://www.govinfo.gov/content/pkg/STATUTE-111/pdf/STATUTE-111-Pg251.pdf",
                          "Sec. 4022(c)(2): the Comptroller General 'shall provide for the termination of the ProPAC and the PPRC' and, to the "
                          "extent feasible, 'for the transfer to the MedPAC of assets and staff'; fund balances are available to MedPAC."),),
                "The Prospective Payment Assessment Commission (FR 440) was terminated into the Medicare Payment Advisory Commission (FR 284).",
                Rejected("Date the merger by the termination GAO set.", "The retained record does not state that date; G2 holds it."),
                original_fr_id=440,
            ),
        ),
        owner_note="Approved in the G1 round (2026-12-04) as one of GOV-A's twelve ready GovMan candidates; the date basis stays open for G2.",
    ),
    _single(
        557, "1994-04-04",
        "The effective date of Proclamation 6662 (59 FR 16507; GovMan misprints it 57 FR 16507)",
        91, None,
        (
            _govinfo("107 Stat. 888, Pub. L. 103-82 sec. 203", "https://www.govinfo.gov/content/pkg/STATUTE-107/pdf/STATUTE-107-Pg785.pdf",
                     "The National and Community Service Trust Act of 1993; Proclamation 6662 acts under its sec. 203(c)(2) and (d)(1)(B) "
                     "and says the Act 'calls for the merger of ACTION with the Corporation no later than March 22, 1995'."),
            _govinfo("59 FR 16507 (1994-04-06), Proclamation 6662", "https://www.govinfo.gov/content/pkg/FR-1994-04-06/html/94-8427.htm",
                     "'all functions of the Director of the ACTION Agency are hereby transferred to the Corporation for National and "
                     "Community Service, effective April 4, 1994.'", "frDocument"),
        ),
        "ACTION (FR 557) transferred its functions to the Corporation for National and Community Service (FR 91).",
        Rejected("Date it 1993-09-21, the Act's enactment.", "The Act authorizes the transfer; the proclamation effects it."),
    ),
    _single(
        108, "1996-10-01",
        "The effective date of the National Imagery and Mapping Agency Act of 1996 (110 Stat. 2677), which moved DMA into NIMA; 117 Stat. 1568 (2003) redesignated NIMA as NGA, and NIMA has no Federal Register record, so the chain collapses onto FR 344",
        344, None,
        (
            _govinfo("110 Stat. 2677, Pub. L. 104-201 title XI (NIMA Act of 1996)", "https://www.govinfo.gov/content/pkg/STATUTE-110/pdf/STATUTE-110-Pg2422.pdf",
                     "Establishes the National Imagery and Mapping Agency and transfers the Defense Mapping Agency's personnel and assets to it."),
            _govinfo("117 Stat. 1568, Pub. L. 108-136 sec. 921", "https://www.govinfo.gov/content/pkg/STATUTE-117/pdf/STATUTE-117-Pg1392.pdf",
                     "'The National Imagery and Mapping Agency of the Department of Defense is hereby redesignated as the National "
                     "Geospatial-Intelligence Agency.'"),
        ),
        "The Defense Mapping Agency (FR 108) went into NIMA, renamed the National Geospatial-Intelligence Agency (FR 344); the Register holds no NIMA record.",
        Rejected("Date it 2003-11-24, the NGA redesignation.", "DMA ceased in 1996; the redesignation renamed its successor."),
    ),
    _single(
        306, "1996-10-01",
        "61 FR 57890 states the transfer under SO 3202 on 1996-10-01 (GovMan prints Sept. 30, 1996; G2 date-basis question)",
        212, None,
        (_govinfo("61 FR 57890 (1996-11-08), FR Doc 96-28756", "https://www.govinfo.gov/content/pkg/FR-1996-11-08/pdf/96-28756.pdf",
                  "USGS notice, Background (p. 57890; the document starts on 57889): 'The National Biological Service was transferred to the "
                  "U.S. Geological Survey and renamed the Biological Resources Division (BRD) under Secretarial Order No. 3202 on October 1, 1996.'", "frNotice"),),
        "The National Biological Service (FR 306) transferred to the Geological Survey (FR 212) as its Biological Resources Division.",
        Rejected("Date it 1996-09-30, GovMan's date.", "The Register notice states October 1, 1996."),
        alternatives=(("1996-09-30", "GovMan's printed date for SO 3202"),),
    ),
)
#: Three of GA5's twelve ready candidates do not seal; they go to the G2 round (coordinator relay of GOV-C,
#: acquisitions/GOV-C/{G2-SHEET.md,MEMOS.md}, 2026-12-05): the category approval covered ready,
#: primary-sourced events, and these turned out not to be.
HELD = (
    {
        "fr_id": 8,
        "reason": "AoA continues as a subcomponent of ACL (77 FR 23250): a re-parenting, not a succession; REF-072 needs a defunct original",
        "proposed_date": "2012-04-18",
        "record": "77 FR 23250",
    },
    {
        "fr_id": 317,
        "reason": "termination with no successor; whether terminations are REF-072 events is the G2 round's class question",
        "proposed_date": "2011-03-02",
        "record": "75 FR 7927 (EO 13531 sec. 7(a))",
    },
    {
        "fr_id": 488,
        "reason": "GOV-C: Treasury's notice 63 FR 57236 gives the effective date 1998-10-28 (GA5 had 1998-10-29), and the statute moves only the Refcorp duties, not the Board as a party; held for G2",
        "proposed_date": "1998-10-28",
        "record": "112 Stat. 908 (Pub. L. 105-216 sec. 14); 63 FR 57236",
    },
)


def _bridge_rows(rosters: Mapping[str, batch1._Roster]) -> list[dict[str, Any]]:
    fr, regs = rosters[FR_REFRESH], rosters[REGS_REFRESH]
    rows = []
    for fr_id, code, basis, reasoning, rejected in BRIDGES:
        source, target = fr.record(fr.iri(fr_id)), regs.record(regs.iri(code))
        for record in (source, target):
            batch1._require(record["publisher_name"] in reasoning, f"FR {fr_id} reasoning does not quote {record['publisher_name']!r}")
        batch1._require(basis in entity_alignments.AGENCY_DECISION_BASES, f"basis {basis!r} is outside REF-038")
        row = {
            "candidate_id": f"same:{fr.token(source['resource_iri'])}:{regs.token(target['resource_iri'])}",
            "relation": "sameEntityAs",
            "relation_iri": agency_projection.ATLAS_SAME_ENTITY_AS,
            "group": "A",
            "proposed_basis": basis,
            "source": source,
            "target": target,
            "reasoning": reasoning,
            "closest_rejected_alternative": rejected.to_dict(),
            "status": batch1.CANDIDATE_STATUS,
        }
        row["content_digest"] = batch1.content_digest(row)
        rows.append(row)
    return rows


def assemble(root: Path) -> dict[str, Any]:
    """The batch's report from the pinned rosters alone, and the digests that bind decisions."""

    august = census.load_five_agency_rosters(root)
    refresh = load_agency_roster_refresh(root)
    by_key = {release.key: release for release in (*august, *refresh)}
    roster = lambda key: batch1._Roster(  # noqa: E731
        by_key[key], {resource.iri: resource for resource in by_key[key].resources}, agency_projection.parent_by_subject(by_key[key])
    )
    rosters = {key: roster(key) for key in (batch1.FR, FR_REFRESH, REGS_REFRESH)}
    candidates = _bridge_rows(rosters)
    merger_rows, merger = batch1._succession_candidates({batch1.FR: rosters[FR_REFRESH]}, (MMA_MERGER,))
    govman_rows, govman = batch1._succession_candidates({batch1.FR: rosters[batch1.FR]}, GOVMAN_EVENTS)
    candidates.extend((*merger_rows, *govman_rows))
    events = sorted((*merger, *govman), key=lambda event: event["event_id"])
    for event in events:
        batch1._require(
            any(record["kind"] in entity_alignments.DATED_PUBLIC_RECORD_KINDS for record in event["public_records"]),
            f"{event['event_id']} rests on no dated public record the release admits",
        )
    manifest = root / EVIDENCE_MANIFEST
    pinned = json.loads(manifest.read_text())
    for item in pinned["retained"]:
        batch1._require(
            batch1._file_digest(manifest.parent / item["file"]) == item["sha256"], f"{item['file']} differs from its manifest pin"
        )
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "owner_reviewer_iri": batch1.OWNER_REVIEWER_IRI,
        "decision_record": entity_alignments.AGENCY_REGISTRY_BATCH_3_DECISION_RECORD,
        "candidates": sorted(candidates, key=lambda row: row["candidate_id"]),
        "events": events,
        "non_emissions": [],
        "no_fr_bridge": [],
        "held": list(HELD),
        "candidates_digest_covers": list(entity_alignments.CANDIDATES_DIGEST_COVERS),
        "inputs": {
            "roster_releases": {key: by_key[key].source_release_digest for key in (batch1.FR, FR_REFRESH, REGS_REFRESH)},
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
        raise SystemExit(f"stale: {', '.join(problems)}; run tools/assemble_agency_registry_batch_3.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
