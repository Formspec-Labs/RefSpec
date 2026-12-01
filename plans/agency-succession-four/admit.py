"""Build and admit the four approved events using the five pinned roster snapshots."""
import argparse
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from refspec.atlas import v3_registry_alignments_entity as registry
from refspec.input_pin import read_verified_file_pin, verify_file_pin
from tools import analyze_agency_roster_identifiers as census
from tools import assemble_agency_registry_batch_1 as batch
from tools import assemble_agency_registry_succession_batch as succession
from tools.assemble_agency_registry_batch_1 import PublicRecord, Rejected, SuccessionEvent, SuccessorRow

ACDA = PublicRecord(
    "statute",
    "22 U.S.C. §§ 6511–6512 and the statutory effective-date note under § 6511",
    "https://www.govinfo.gov/content/pkg/USCODE-2024-title22/html/USCODE-2024-title22-chap74.htm",
    "Section 6511 abolishes the agency. The effective-date note records April 1, 1999 as the abolition date. "
    "Section 6512 transfers all agency and director functions to the Secretary of State. Its reference note points to the same effective-date provision.",
)
FCS = PublicRecord(
    "frDocument",
    "63 FR 9721, FR Doc 98-4949, Child Nutrition and WIC Reauthorization Act Amendments",
    "https://www.govinfo.gov/content/pkg/FR-1998-02-26/pdf/98-4949.pdf",
    "The first printed page attributes the rule to the Food and Consumer Service and identifies its rename to Food and Nutrition Service. "
    "The date exception applies November 25, 1997 to the chapter II heading and references. April 27, 1998 governs the other provisions.",
)
RTC = PublicRecord(
    "frDocument",
    "61 FR 53494, FR Doc 96-25726, FDIC Clarification of Applicability of Statement of Policy on Foreclosure Consent and Redemption Rights",
    "https://www.govinfo.gov/content/pkg/FR-1996-10-11/html/96-25726.htm",
    "The clarification says FDIC succeeded RTC as conservator or receiver upon RTC’s termination on December 31, 1995. "
    "Corporate assets transferred to the FSLIC Resolution Fund. January 1, 1996 was the first day after termination and the policy’s effective date.",
)

SINGLE_SUCCESSOR_EVENTS = (
    SuccessionEvent(
        (31,), "1999-04-01", "The abolition date specified in the statutory effective-date note under 22 U.S.C. § 6511.",
        (SuccessorRow(
            476, "Functions of the former agency, director and its offices or components exercised immediately before abolition.", (ACDA,),
            "The agency ceased and its functions transferred to the Secretary of State. The Federal Register roster identifies the State Department as the successor organization bearing that office.",
            Rejected("Use the October 21, 1998 enactment date.", "The law gives the abolition and transfer a separate effective date."),
        ),),
        owner_note="The proposal refers to the transferred functions. The Secretary of State is the statutory recipient, and FR 476 names the recipient department.",
    ),
    SuccessionEvent(
        (198,), "1997-11-25", "The exception for the chapter II heading and references in the printed DATES paragraph on 63 FR 9721.",
        (SuccessorRow(
            200, "Department of Agriculture food and nutrition functions under the renamed 7 CFR chapter II organization.", (FCS,),
            "The rule explicitly identifies the rename and when the relevant heading and references took effect.",
            Rejected("Use April 27, 1998 from the same dates paragraph.", "The first paragraph makes a specific exception for the renamed chapter heading and references."),
        ),),
        owner_note="The separately adjudicated 2026 event from FR 200 to FR 625 supplies the later lineage. A two-way transition using the same current roster resources would need a distinct earlier organization identity before review.",
    ),
    SuccessionEvent(
        (452,), "1995-12-31", "The FDIC notice states that the succession occurred upon termination on December 31, 1995.",
        (SuccessorRow(
            164, "Conservatorship or receivership for the affected institutions, and management of the fund receiving RTC’s corporate assets.", (RTC,),
            "The FDIC notice distinguishes statutory succession for the conservatorship and receivership from the fund receiving the corporate assets.",
            Rejected("Record FDIC as the direct recipient of every RTC corporate asset.", "The notice identifies the separate resolution fund as the asset recipient and describes FDIC’s management role."),
        ),),
        date_alternatives=(
            ("1996-01-01", "The effective date of the FDIC foreclosure policy clarification and the first day after termination."),
        ),
        owner_note="The proposed relationship covers the specifically stated receivership, conservatorship and fund-management roles.",
    ),
)

BOEMRE = PublicRecord(
    "frDocument", "76 FR 64432 (October 18, 2011), FR Doc 2011-22675",
    'https://www.govinfo.gov/content/pkg/FR-2011-10-18/pdf/2011-22675.pdf',
    "Printed page 64432, DATES in column 1 and Background in column 2, date the split of the remaining "
    "BOEMRE components to October 1, 2011. Responsibilities in columns 2 and 3 describe both recipients.",
)
SPLIT = SuccessionEvent(
    (568,), "2011-10-01",
    "Column 1 gives the effective date. Column 2 expressly dates the separation of the remaining bureau into BOEM and BSEE.",
    (
        SuccessorRow(575,
            "Conventional and renewable offshore energy management, including leasing, planning, resource evaluation, environmental studies and economic analysis.",
            (BOEMRE,), "The rule assigns offshore resource management to BOEM and places its regulations in 30 CFR chapter V.",
            Rejected("BOEM took the whole remaining bureau.", "The rule separately assigns field operations and enforcement to BSEE.")),
        SuccessorRow(576,
            "Safety and environmental enforcement, including field permitting, inspections, investigations, penalties, oil spill response and training.",
            (BOEMRE,), "The rule assigns field operations and enforcement to BSEE and retains its regulations in 30 CFR chapter II.",
            Rejected("BSEE took the whole remaining bureau.", "BOEM took the offshore energy management functions.")),
    ),
    owner_note="Proposed for owner review. On October 1, 2010 only the former Minerals Revenue Management component's "
    "functions transferred to the Office of Natural Resources Revenue (FR 586). The pinned Federal Register roster "
    "has no separate record for that component. FR 568 continued until the remaining bureau split in 2011.",
)

ROOT = Path(__file__).resolve().parents[2]
PLAN = Path(__file__).resolve().parent.relative_to(ROOT)
MANIFEST = PLAN / "evidence/manifest.json"
MANIFEST_HASH = "sha256:3be0f099405366a7d200ec3ef423324a910b6d333cb1c883d9d6f6c25eeb2203"
APPROVED_DIGEST = "sha256:d20e366581fb9739b5a364cc57b847987535b8f9cf369620169c6fd18d5fa281"


def build(rosters, original):
    report = registry._read_plan(original.candidates)
    manifest = json.loads(read_verified_file_pin(
        ROOT / MANIFEST, expected_sha256=MANIFEST_HASH, expected_byte_length=1501,
    ))
    prior = report["inputs"]["evidence_manifest"]
    if prior != manifest["existing_fr200_source_pin"] or batch._file_digest(ROOT / prior["path"]) != prior["sha256"]:
        raise ValueError("FR200 evidence manifest differs from the base pin")
    for source in manifest["sources"]:
        verify_file_pin(
            ROOT / source["file"], expected_byte_length=source["size"],
            expected_sha256="sha256:" + source["sha256"],
        )

    rows, events = batch._succession_candidates(batch._rosters(rosters), (*SINGLE_SUCCESSOR_EVENTS, SPLIT))
    report["candidates"].extend(rows)
    report["candidates"].sort(key=lambda row: (row["source"]["id"], row["target"]["id"]))
    report["events"].extend(events)
    report["events"].sort(key=lambda event: event["originals"][0]["id"])
    report["inputs"]["evidence_manifest"] = {"path": MANIFEST.as_posix(), "sha256": MANIFEST_HASH}
    report["candidates_digest"] = batch._digest({key: report[key] for key in report["candidates_digest_covers"]})
    del report["digest"]
    report["digest"] = batch._digest(report)
    return batch._canonical_json_bytes(report) + b"\n"


def admit(roster_root, output):
    rosters = census.load_five_agency_rosters(roster_root)
    batches = list(registry.agency_registry_batches(include_fr_batch_2=True))
    index, = (i for i, item in enumerate(batches) if item.candidates.logical_path == succession.REPORT_JSON.as_posix())
    original = batches[index]
    payload = build(rosters, original)
    # Give the two approved inputs their own release identities. The loader
    # checks their raw pins, decision content digests and event counts.
    candidates = registry._plan_pin(
        (PLAN / "candidates.json").as_posix(),
        "sha256:8cc64fa8043cb1316d32cc4dc0b60035387ec372bd19128dbe1364c892d9ed23", 25400, original.candidates.role,
    )
    decisions = registry._plan_pin(
        (PLAN / "decisions.json").as_posix(),
        "sha256:3a8f56e53f7dd6e7a1110230ea520606eb3adc465812bc4f67363a1a2c3a4e4f", 1918, original.decisions.role,
    )
    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "candidates.json"
        candidate.write_bytes(payload)
        batches[index] = original._replace(
            candidates=replace(candidates, path=candidate), decisions=decisions,
            candidates_digest=APPROVED_DIGEST, parity=(0, 5, 0),
        )
        release = registry.load_agency_registry_mapping_release(rosters, batches=batches)
    with output.open("xb") as target:
        target.write(payload)
    print(f"{release.metadata['eventCount']} registry events; candidate {candidates.sha256}; {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roster_root", type=Path, help="checkout containing the pinned roster snapshots")
    parser.add_argument("output", type=Path, help="new candidate JSON file")
    args = parser.parse_args()
    try:
        admit(args.roster_root.resolve(), args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
