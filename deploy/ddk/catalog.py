"""Build the RefSpec public catalog with the standard DDK external table publisher."""

from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
from ddk import publication as dp
from ddk.docspec_recipe_gate import pyarrow_schema_to_odcs
from ddk.documents import json_dumps
from sources import AGENT, BASE, PEERS, digest, inputs, peers

PUBLISHER_DISCOVERY_EXT = "urn:ddk:publisher:discovery"

PREFIX = "ddk-catalogs/refspec"
CATALOG = "urn:refspec:catalog:public"
ORG = "agency-registry-organizations"
PROJECTION = "agency-projection"
CONCEPTS = "atlas-concepts"
AGENCY_CODE = "urn:ddk:regulatory:concept:agency-code"
FR_AGENCY = "urn:ddk:regulatory:concept:federal-register-agency"
ANCHOR = "urn:refspec:agency-registry:anchor"


# Tables whose rows only say that one thing goes with another. The viewer shows them
# inside the connections of the tables they join, not in the list of datasets.
LINKING_TAG = "kind:linking"
LINKING_TABLES = {
    PROJECTION,
    "agency-anchors",
    "agency-registry-bridges",
    "agency-registry-current-successors",
    "agency-registry-lcnaf-links",
    "atlas-relations",
}


class Table(NamedTuple):
    title: str
    description: str
    row: str
    technical_notes: str
    keys: str


# Displayed wording, the precise technical wording, and observed stable keys.
# Some publisher records legitimately repeat, so they have no key.
TABLES = {
    PROJECTION: Table(
        title="Agency codes matched to agencies",
        description=(
            "Shows which federal agency each Regulations.gov code stands for, with the evidence for each match. The"
            " matches were reviewed. Codes with no match are in Agency codes without a match."
        ),
        row="One agency code and the agency it was matched to.",
        technical_notes="One Regulations.gov agency code and its reviewed counterpart, relation and evidence.",
        keys="source_value",
    ),
    "agency-projection-unresolved": Table(
        title="Agency codes without a match",
        description="Regulations.gov agency codes that couldn't be matched to a federal agency, with the reason for each.",
        row="One agency code and why it has no match.",
        technical_notes="One agency code with no accepted counterpart and the reason.",
        keys="source_value",
    ),
    ORG: Table(
        title="Federal agencies in the Federal Register",
        description=(
            "Federal agencies as the Federal Register lists them, with their ID numbers, parent agencies and the "
            "agencies that replaced them."
        ),
        row="One agency.",
        technical_notes="One Federal Register agency with its numeric ID, slug, parent and reported successors.",
        keys="resource_iri",
    ),
    "agency-registry-aliases": Table(
        title="Other names for federal agencies",
        description="Other names and short names used for federal agencies. Each was reviewed, and the evidence is included.",
        row="One other name for one agency.",
        technical_notes="One reviewed agency alias with its scope, supporting records and decision.",
        keys="alias_id",
    ),
    "agency-registry-bridges": Table(
        title="Federal agencies matched across lists",
        description="Links between an agency in the Federal Register and the same agency in another list. Each link was reviewed.",
        row="One link between two lists.",
        technical_notes="One reviewed link between a Federal Register agency and another roster.",
        keys="candidate_id",
    ),
    "agency-registry-current-successors": Table(
        title="Agencies that replaced older agencies",
        description=(
            "Former federal agencies and the agencies that do their work now. A former agency can have several "
            "replacements."
        ),
        row="One former agency and one agency that replaced it.",
        technical_notes="One original and successor pair. An agency may have several successors.",
        keys="original successor",
    ),
    "agency-registry-events": Table(
        title="Changes to federal agencies",
        description="When federal agencies were created, renamed, merged or replaced, with the evidence for each change.",
        row=(
            "One result of one change. A change with several results has several rows, and a merger can repeat its "
            "result once for each former agency."
        ),
        technical_notes=(
            "One outcome of a dated agency change, including the supporting records. A merger repeats the event and "
            "result once per original, so the pair is not a key."
        ),
        keys="",
    ),
    "agency-registry-non-emissions": Table(
        title="Agency matches that were turned down",
        description=(
            "Possible matches between agency names that reviewers decided not to accept, with the reason. Useful "
            "for checking a name that seems to be missing."
        ),
        row="One match that was turned down.",
        technical_notes="One proposed match that reviewers declined, with the reason.",
        keys="item_id",
    ),
    "agency-registry-components": Table(
        title="Agencies missing from the Federal Register list",
        description=(
            "Agencies that have their own record in the government's Federal Hierarchy but aren't in the Federal "
            "Register's list, with their parent agency and former name. So far this is only the Cybersecurity and "
            "Infrastructure Security Agency (CISA)."
        ),
        row="One agency.",
        technical_notes="One Federal Hierarchy component with no Federal Register record, with its reviewed parent and redesignation.",
        keys="resource_iri",
    ),
    "agency-registry-lcnaf-links": Table(
        title="Federal agencies matched to Library of Congress names",
        description=(
            "The Library of Congress name record for a federal agency. Use it to find the agency in library "
            "catalogs. The matches were approved as a group."
        ),
        row="One agency and its Library of Congress name record.",
        technical_notes="One approved link from a Federal Register agency to a Library of Congress Name Authority File ID.",
        keys="link_id",
    ),
    "agency-registry-fiscal-codes": Table(
        title="Spending codes for federal agencies",
        description=(
            "The codes that federal spending and contract records use for each agency, from USAspending. Use them to "
            "connect an agency to its spending. Different agencies can share an accounting code."
        ),
        row="One code for one agency, from one row of the USAspending list.",
        technical_notes=(
            "One FPDS, CGAC or FREC code attached to a Federal Hierarchy record by exact code. FPDS codes identify "
            "the record. CGAC and FREC codes are attributes and must not be used to merge agencies."
        ),
        keys="row_locator namespace",
    ),
    "agency-registry-fiscal-code-residue": Table(
        title="Spending codes without a match",
        description="Rows of the USAspending agency list that couldn't be matched to one agency, with the reason for each.",
        row="One row of the USAspending list.",
        technical_notes="One USAspending source row that attached no FPDS code to a Federal Hierarchy record, with the reason.",
        keys="row_locator",
    ),
    "agency-anchors": Table(
        title="Agency ID numbers for finding hearing witnesses",
        description=(
            "Federal Register agency ID numbers written the way the Congressional Tech catalog writes them. Use it "
            "to connect agencies to the witnesses who spoke for them."
        ),
        row="One agency ID number. Past numbers are kept separately.",
        technical_notes="One Federal Register ID in Congressional Tech witness organization key format. Historical IDs stay separate.",
        keys="anchor",
    ),
    "atlas-schemes": Table(
        title="Subject lists and vocabularies",
        description=(
            "The official lists of subjects, agencies and codes that this catalog brings together. Some have no "
            "name because their publisher didn't supply one."
        ),
        row="One subject list or vocabulary.",
        technical_notes="One vocabulary in the US civic core pack. A name is shown when supplied.",
        keys="scheme",
    ),
    CONCEPTS: Table(
        title="Subject terms and codes",
        description=(
            "The terms and codes in each subject list, with the name each publisher prefers. Different lists can "
            "use the same word for different things."
        ),
        row="One term or code in one list.",
        technical_notes="One vocabulary resource, including its preferred label, source release and record identifier.",
        keys="resource",
    ),
    "atlas-labels": Table(
        title="Names for subject terms",
        description=(
            "The preferred and other names for each subject term, with the language. Use it to find a term by a "
            "different word."
        ),
        row="One name for one term.",
        technical_notes="One preferred or alternative label, with its role and language.",
        keys="label_id",
    ),
    "atlas-relations": Table(
        title="How subject terms are related",
        description=(
            "Links between subject terms, such as broader and narrower, and matches between different lists. It also "
            "has the subjects given to each part of the federal regulations. Some links come from the publisher and "
            "some were worked out by rules. Each row says which."
        ),
        row="One link between two terms.",
        technical_notes=(
            "One native relation, crosswalk assertion, derived relation or cross-ring link from a CFR part to a "
            "Federal Register topic. The assertion kind distinguishes them."
        ),
        keys="statement_id",
    ),
    "identifier-definitions": Table(
        title="What each ID number means",
        description=(
            "Explains the kinds of ID numbers used across these catalogs, such as docket and bill numbers, with the"
            " rules for writing them."
        ),
        row="One kind of ID number.",
        technical_notes="One shared identifier definition, including its source rules and canonical references.",
        keys="name",
    ),
    "usc-act-sections": Table(
        title="Where laws were placed in the U.S. Code",
        description=(
            "Shows which U.S. Code section each part of a law went to, from the official table known as Table III. "
            "Current through Public Law 119-73."
        ),
        row="One section of one law and where it went.",
        technical_notes="One Act section classified by the Office of the Law Revision Counsel in Table III at 119-73.",
        keys="",
    ),
    "usc-popular-names": Table(
        title="Popular names of federal laws",
        description=(
            'Common names of laws, such as those ending in "Act", and where to find each one. From the House office'
            " that maintains the U.S. Code, current through Public Law 119-102."
        ),
        row="One name, or one pointer to another name.",
        technical_notes="One popular name index entry or cross-reference at release point 119-102.",
        keys="",
    ),
    "usc-oracle-chapters": Table(
        title="Chapters of the U.S. Code",
        description=(
            "Chapter numbers and headings in the U.S. Code, the official collection of general federal laws. "
            "Current through Public Law 119-102."
        ),
        row="One chapter.",
        technical_notes="One U.S. Code chapter at release point 119-102.",
        keys="title chapter",
    ),
    "usc-oracle-sections": Table(
        title="Sections of the U.S. Code",
        description=(
            "Section numbers and headings in the U.S. Code, including sections marked as repealed or moved. The "
            "text of the law isn't included. Current through Public Law 119-102."
        ),
        row="One printed section or note about its status. A number can appear more than once.",
        technical_notes="One printed section or status marker at 119-102. A number may recur.",
        keys="",
    ),
    "usc-oracle-subsections": Table(
        title="Subsections of the U.S. Code",
        description=(
            "The lettered subsections in each section of the U.S. Code. Appendix titles aren't included, and "
            "neither is the text. Current through Public Law 119-102."
        ),
        row="One subsection.",
        technical_notes="One subsection designation in a non-appendix title at 119-102.",
        keys="title section sub",
    ),
    "usc-oracle-ranges": Table(
        title="Section ranges in the U.S. Code",
        description=(
            'Groups of U.S. Code sections printed as a range, such as "101 to 105", often because they were '
            "repealed. Current through Public Law 119-102."
        ),
        row="One printed range.",
        technical_notes="One printed section range at 119-102, retaining its bounds and status.",
        keys="",
    ),
    "usc-oracle-annual-sections": Table(
        title="U.S. Code sections by year, 1994 to 2024",
        description=(
            "Which section numbers were in force in each yearly edition of the U.S. Code from 1994 to 2024. The "
            "text isn't included."
        ),
        row="One section in one yearly edition.",
        technical_notes="One live section in a 1994–2024 annual edition, with title and appendix flag.",
        keys="",
    ),
    "usc-oracle-annual-ranges": Table(
        title="U.S. Code section ranges by year, 1994 to 2024",
        description="Groups of U.S. Code sections printed as a range in each yearly edition from 1994 to 2024.",
        row="One printed range in one yearly edition.",
        technical_notes="One range as printed in a 1994–2024 annual edition.",
        keys="",
    ),
}
PRESETS = [
    {
        "id": "epa",
        "title": "Environmental Protection Agency",
        "dataset": PROJECTION,
        "columns": ["source_value", "pref_label", "org", "relation", "basis"],
        "filters": [{"column": "source_value", "op": "eq", "value": "EPA"}],
        "limit": 5,
    },
    {
        "id": "crosswalks",
        "title": "Vocabulary mappings",
        "dataset": "atlas-relations",
        "columns": ["subject", "predicate", "object", "statement_id"],
        "filters": [{"column": "assertion_kind", "op": "eq", "value": "MappingAssertion"}],
        "limit": 10,
    },
]
LOOKUPS = [
    {"dataset": name, "fields": fields.split(), "cardinality": "one-to-many"}
    for name, fields in [
        (ORG, "slug"),
        (ORG, "fr_id"),
        ("atlas-labels", "resource"),
        ("atlas-relations", "subject"),
        ("atlas-relations", "object"),
        ("usc-oracle-sections", "title section"),
        ("usc-act-sections", "table3_key"),
        ("usc-popular-names", "name_key"),
    ]
]
CONCEPT = {
    (PROJECTION, "source_value"): AGENCY_CODE,
    ("agency-projection-unresolved", "source_value"): AGENCY_CODE,
    (ORG, "slug"): FR_AGENCY,
    ("agency-anchors", "anchor"): ANCHOR,
}


def relationship(source, field, target, key, meaning, peer=None, cardinality="many_to_one"):
    def endpoint(name, fields):
        return {"dataset": name, "paths": [[{"field": f}] for f in fields.split()]}

    dest = endpoint(target, key)
    if peer:
        dest["catalog"] = peer
    return {
        "id": f"urn:refspec:rel:{source}:{field.replace(' ', '-')}:{peer or 'local'}:{target}",
        "source": endpoint(source, field),
        "target": dest,
        "match": "equal",
        "cardinality": cardinality,
        "nulls": "skip",
        "scope": "version_pair" if peer else "same_release",
        "meaning": meaning,
        "resolution": "unresolved_allowed",
        "unresolvedReason": "scope_boundary",
    }


def relationships():
    for table, field in [
        (ORG, "parent"),
        (PROJECTION, "org"),
        ("agency-registry-aliases", "fr_resource"),
        ("agency-registry-bridges", "subject"),
        ("agency-registry-current-successors", "original"),
        ("agency-registry-current-successors", "successor"),
        ("agency-registry-events", "result"),
        ("agency-registry-components", "parent"),
        ("agency-registry-lcnaf-links", "fr_resource"),
        ("agency-anchors", "resource_iri"),
        ("agency-registry-non-emissions", "subject"),
    ]:
        yield relationship(
            table, field, ORG, "resource_iri", f"Open the Federal Register organization named by {field}."
        )
    yield relationship(
        ORG,
        "resource_iri",
        "agency-anchors",
        "resource_iri",
        "Find the corresponding witness organization key.",
        cardinality="one_to_many",
    )
    yield relationship(
        "agency-registry-fiscal-codes",
        "holder",
        "agency-registry-bridges",
        "object",
        "Find the Federal Register agency matched to the agency that holds this code. Most agencies here have no match yet.",
        cardinality="many_to_many",
    )
    yield relationship(
        CONCEPTS, "scheme", "atlas-schemes", "scheme", "Open the vocabulary that contains this resource."
    )
    for source, field in [("atlas-labels", "resource"), ("atlas-relations", "subject"), ("atlas-relations", "object")]:
        yield relationship(source, field, CONCEPTS, "resource", f"Open the {field} in the referenced vocabulary.")
    yield relationship(
        CONCEPTS,
        "resource",
        "atlas-labels",
        "resource",
        "Read labels in the available languages.",
        cardinality="one_to_many",
    )
    yield relationship(
        CONCEPTS,
        "resource",
        "atlas-relations",
        "subject",
        "Inspect outgoing assertions and crosswalks.",
        cardinality="one_to_many",
    )
    yield relationship(
        "usc-oracle-subsections",
        "title section",
        "usc-oracle-sections",
        "title section",
        "Find every entry for this section at the same release point.",
        cardinality="many_to_many",
    )
    yield relationship(
        "usc-oracle-annual-sections",
        "title section",
        "usc-oracle-sections",
        "title section",
        "Find the same section number in the current U.S. Code. Repealed and renumbered sections have no match.",
        cardinality="many_to_many",
    )
    yield relationship(
        "usc-popular-names",
        "table3_key",
        "usc-act-sections",
        "table3_key",
        "Find Table III classifications for the named Act.",
        cardinality="many_to_many",
    )
    for peer in ("spicygov", "spicyregs"):
        yield relationship(
            PROJECTION,
            "source_value",
            "agency-stats",
            "agency_code",
            "Inspect docket, comment and document counts by Regulations.gov code.",
            peer,
        )
    yield relationship(
        ORG,
        "slug",
        "organization-crosswalk",
        "agency_id",
        "Look up the organization by Federal Register slug in SpicyEntities.",
        "spicyentities",
        "many_to_many",
    )
    yield relationship(
        "agency-anchors",
        "anchor",
        "organizations",
        "anchor",
        "Find Congressional Tech witness organizations with this Federal Register anchor.",
        "congressional-tech",
        "one_to_many",
    )


def annotate(prop, field):
    prop["required"] = not field.nullable
    if pa.types.is_struct(field.type):
        for sub, child in zip(prop["properties"], field.type, strict=True):
            annotate(sub, child)
    elif pa.types.is_list(field.type):
        annotate(prop["items"], field.type.value_field)
    else:
        prop["physicalType"] = str(field.type)


def table_spec(name, path, key):
    parquet = pq.ParquetFile(path)
    schema = parquet.schema_arrow
    wording = TABLES[name]
    keys = wording.keys.split()
    if keys:
        columns = parquet.read(columns=keys)
        if (
            any(column.null_count for column in columns.columns)
            or columns.group_by(keys).aggregate([]).num_rows != columns.num_rows
        ):
            raise ValueError(f"Missing or repeated key in {name}: {keys}")
    props = pyarrow_schema_to_odcs(schema, pa)
    for prop, field in zip(props, schema, strict=True):
        annotate(prop, field)
        if field.name in keys:
            prop.update(primaryKey=True, primaryKeyPosition=keys.index(field.name) + 1)
        if iri := CONCEPT.get((name, field.name)):
            prop["customProperties"] = [
                {"vendor": "ddk", "property": "concept", "value": iri},
                {
                    "vendor": "ddk",
                    "property": "conceptKind",
                    "value": "attribute" if iri == FR_AGENCY else "identifier",
                },
            ]
    contract = {
        "apiVersion": "v3.2.0",
        "kind": "DataContract",
        "id": f"urn:refspec:odcs:{name}",
        "name": wording.title,
        "version": "1.0.0",
        "status": "active",
        "domain": "RefSpec",
        "description": {"purpose": wording.description},
        **({"tags": [LINKING_TAG]} if name in LINKING_TABLES else {}),
        "schema": [
            {
                "id": name,
                "name": name,
                "logicalType": "object",
                "properties": props,
                "businessName": wording.title,
                "description": wording.description,
                "dataGranularityDescription": wording.row,
                "customProperties": [
                    {"vendor": "refspec", "property": "technicalNotes", "value": wording.technical_notes}
                ],
            }
        ],
    }
    member = dp.ExternalParquetObjectSpec(
        name, key, digest(path), path.stat().st_size, parquet.metadata.num_rows, url=f"{BASE}/{key}"
    )
    derived = name.startswith("atlas-") or name in {"agency-anchors", "identifier-definitions"}
    return dp.ExternalTableSpec(
        name,
        contract,
        (member,),
        title=wording.title,
        description=wording.description,
        row_meaning=wording.row,
        role="derived" if derived else "source_record",
        origin="rule" if derived else "publisher",
    )


def discovery_record(spec: dp.ExternalTableSpec) -> dict:
    """Build one urn:ddk:publisher:discovery v1 record with honest per-table terms."""
    name = spec.table_name
    contract = spec.contract
    assert isinstance(contract, dict), f"Expected dict contract for {name}"
    source_sha256 = sha256((json_dumps(contract) + "\n").encode("utf-8")).hexdigest()
    target = {
        "kind": "dataset",
        "datasetId": spec.catalog_id or f"urn:ddk:dataset:{name}",
        "definition": {
            "contractId": str(contract["id"]),
            "version": str(contract["version"]),
            "object": name,
            "sourceSha256": source_sha256,
        },
    }
    if name.startswith("usc-"):
        return {
            "target": target,
            "publishers": [
                {
                    "name": "Office of the Law Revision Counsel, U.S. House of Representatives",
                    "url": "https://uscode.house.gov/",
                }
            ],
            "terms": [
                {
                    "label": "U.S. federal government work (public domain under 17 U.S.C. § 105)",
                    "scope": "data",
                    "url": "https://www.law.cornell.edu/uscode/text/17/105",
                }
            ],
        }
    if name.startswith("agency-"):
        return {
            "target": target,
            "publishers": [
                {"name": "Office of the Federal Register & Regulations.gov"},
                {"name": "Formspec Labs LLC (RefSpec)", "url": "https://github.com/Formspec-Labs/RefSpec"},
            ],
            "terms": [
                {
                    "label": "Underlying U.S. federal agency records (public domain under 17 U.S.C. § 105)",
                    "scope": "data",
                    "url": "https://www.law.cornell.edu/uscode/text/17/105",
                },
                {
                    "label": "RefSpec reviewed agency crosswalks and annotations — CC BY 4.0 (Formspec Labs LLC)",
                    "scope": "derivedView",
                    "url": "https://creativecommons.org/licenses/by/4.0/",
                },
            ],
        }
    if name == "identifier-definitions":
        return {
            "target": target,
            "publishers": [
                {"name": "Formspec Labs LLC (RefSpec)", "url": "https://github.com/Formspec-Labs/RefSpec"}
            ],
            "terms": [
                {
                    "label": "RefSpec specification and identifier definitions — CC BY 4.0 (Formspec Labs LLC)",
                    "scope": "data",
                    "url": "https://creativecommons.org/licenses/by/4.0/",
                }
            ],
        }
    # Mixed vocabulary atlas tables (atlas-schemes, atlas-concepts, atlas-labels, atlas-relations)
    return {
        "target": target,
        "publishers": [
            {"name": "Formspec Labs LLC (RefSpec US Civic Core Vocabulary Pack)", "url": "https://github.com/Formspec-Labs/RefSpec"}
        ],
        "terms": [
            {
                "label": "Mixed upstream vocabulary terms: verify per-scheme rights metadata (includes ODC-BY FAST, CC BY-SA 4.0 ELSST, NLM MeSH attribution terms, and sources with unstated reuse terms such as DOE/OSTI)",
                "scope": "data",
                "url": "https://github.com/Formspec-Labs/RefSpec/blob/main/NOTICE",
            },
            {
                "label": "RefSpec crosswalk packaging and original specification metadata — CC BY 4.0 (Formspec Labs LLC)",
                "scope": "derivedView",
                "url": "https://creativecommons.org/licenses/by/4.0/",
            },
        ],
        "cautions": [
            {
                "summary": "Not a uniform public-domain dataset: individual vocabularies carry distinct attribution, share-alike, or unstated reuse terms.",
                "details": "Check source_release and per-scheme rights metadata before republishing individual vocabulary rows (for example, ODC-BY for FAST, CC BY-SA 4.0 for ELSST, NLM MeSH attribution rules, and DOE/OSTI where a website footer is not a dataset license).",
            }
        ],
        "unknowns": [
            {
                "fact": "Upstream dataset reuse terms for selected schemes (e.g., DOE/OSTI)",
                "reason": "Some upstream vocabulary publishers do not supply an explicit dataset reuse license; RefSpec preserves rightsStatus='notStated' rather than inferring permission.",
            }
        ],
    }


def discovery_extension(tables: list[dp.ExternalTableSpec]) -> dict:
    """Build the urn:ddk:publisher:discovery (schemaVersion 1) extension for all published RefSpec tables."""
    return {
        "schemaVersion": 1,
        "records": [discovery_record(spec) for spec in tables],
    }


def build(cache: Path, out: Path, prior=None, expected=None):
    bound = peers(cache / "peers")
    imports = {
        alias: {"id": pin["id"], "audience": "public", "lockSha256": pin["lockSha256"]} for alias, pin in PEERS.items()
    }
    tables, paths = [], {}
    for name, path, key in inputs(cache / "release", out / "data"):
        tables.append(table_spec(name, path, key))
        paths[key] = path
    if {t.table_name for t in tables} != TABLES.keys():
        raise ValueError("Incomplete RefSpec table inventory")
    destination = dp.RemoteDestination(
        owned_prefix="s3://spicy-regs",
        release_prefix=f"{PREFIX}/releases",
        pointer_key=f"{PREFIX}/current.json",
        properties={"public_base_url": BASE, "bucket": "spicy-regs"},
    )
    bundle = dp.build_external_generation_bundle(
        dataset="refspec",
        catalog_id=CATALOG,
        project_id="urn:refspec:project:public",
        authority="urn:refspec",
        tables=tables,
        destination=destination,
        output_dir=out / "catalog",
        bundle_dir=out / "bundle",
        expected_prior_release_id=prior,
        expected_pointer=expected,
        observed_at="2026-12-26T03:14:46Z",
        user_agent=AGENT,
        local_parquet_paths=paths,
        imports=imports,
        peer_catalogs=bound,
        relationships=list(relationships()),
        extensions={
            dp.LOOKUP_KEYS_EXT: LOOKUPS,
            PUBLISHER_DISCOVERY_EXT: discovery_extension(tables),
        },
        read_presets=PRESETS,
        synthesize_iceberg=False,
    )
    return bundle, paths
