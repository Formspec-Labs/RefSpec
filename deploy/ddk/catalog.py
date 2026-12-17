"""Build the RefSpec public catalog with the standard DDK external table publisher."""

from hashlib import sha256
from pathlib import Path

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

# Row meaning and observed stable keys. Some publisher records legitimately repeat.
TABLES = {
    PROJECTION: (
        "One Regulations.gov agency code and its reviewed counterpart, relation and evidence.",
        "source_value",
    ),
    "agency-projection-unresolved": ("One agency code with no accepted counterpart and the reason.", "source_value"),
    ORG: ("One Federal Register agency with its numeric ID, slug, parent and reported successors.", "resource_iri"),
    "agency-registry-aliases": (
        "One reviewed agency alias with its scope, supporting records and decision.",
        "alias_id",
    ),
    "agency-registry-bridges": (
        "One reviewed link between a Federal Register agency and another roster.",
        "candidate_id",
    ),
    "agency-registry-current-successors": (
        "One original and successor pair. An agency may have several successors.",
        "original successor",
    ),
    "agency-registry-events": (
        "One outcome of a dated agency change, including the supporting records.",
        "event_id result",
    ),
    "agency-registry-non-emissions": ("One proposed match that reviewers declined, with the reason.", "item_id"),
    "agency-anchors": (
        "One Federal Register ID in Congressional Tech witness organization key format. Historical IDs stay separate.",
        "anchor",
    ),
    "atlas-schemes": ("One vocabulary in the US civic core pack. A name is shown when supplied.", "scheme"),
    CONCEPTS: (
        "One vocabulary resource, including its preferred label, source release and record identifier.",
        "resource",
    ),
    "atlas-labels": ("One preferred or alternative label, with its role and language.", "label_id"),
    "atlas-relations": (
        "One native relation, crosswalk assertion or derived relation. The assertion kind distinguishes them.",
        "statement_id",
    ),
    "identifier-definitions": (
        "One shared identifier definition, including its source rules and canonical references.",
        "name",
    ),
    "usc-act-sections": (
        "One Act section classified by the Office of the Law Revision Counsel in Table III at 119-73.",
        "",
    ),
    "usc-popular-names": ("One popular name index entry or cross-reference at release point 119-73.", ""),
    "usc-oracle-chapters": ("One U.S. Code chapter at release point 119-102.", "title chapter"),
    "usc-oracle-sections": ("One printed section or status marker at 119-102. A number may recur.", ""),
    "usc-oracle-subsections": ("One subsection designation in a non-appendix title at 119-102.", "title section sub"),
    "usc-oracle-ranges": ("One printed section range at 119-102, retaining its bounds and status.", ""),
    "usc-oracle-annual-sections": ("One live section in a 1994–2024 annual edition, with title and appendix flag.", ""),
    "usc-oracle-annual-ranges": ("One range as printed in a 1994–2024 annual edition.", ""),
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
        ("agency-anchors", "resource_iri"),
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
    description, fields = TABLES[name]
    keys = fields.split()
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
    title = name.replace("usc-oracle", "U.S. Code").replace("usc-", "U.S. Code ").replace("-", " ")
    title = title[0].upper() + title[1:]
    contract = {
        "apiVersion": "v3.2.0",
        "kind": "DataContract",
        "id": f"urn:refspec:odcs:{name}",
        "name": title,
        "version": "1.0.0",
        "status": "active",
        "domain": "RefSpec",
        "description": {"purpose": description},
        "schema": [
            {
                "id": name,
                "name": name,
                "logicalType": "object",
                "properties": props,
                "businessName": title,
                "description": description,
                "dataGranularityDescription": description,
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
        title=title,
        description=description,
        row_meaning=description,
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
        observed_at="2026-12-16T05:23:49Z",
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
