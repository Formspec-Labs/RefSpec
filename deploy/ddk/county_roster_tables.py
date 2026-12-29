"""Census tables and catalog entries for the two active geography lists."""

from types import SimpleNamespace

import pyarrow as pa

from refspec.civic.counties_roster import build_rosters
from refspec.spicyentities.keys import CONCEPT_COUNTY_FIPS_2022, CONCEPT_STATE_ABBR, CONCEPT_STATE_FIPS

# These use the attributes consumed by catalog.table_spec without importing the catalog into its own inputs.
COUNTY_ROSTER_TABLES = {
    "us-states": SimpleNamespace(
        title="U.S. states and other Census areas",
        description="Find a name, abbreviation or two-digit FIPS code and check which areas report election data.",
        row="One state, district, territory, freely associated state or group of minor outlying islands.",
        technical_notes=(
            "The Census state file supplies 57 codes. Its companion table supplies three freely associated states. "
            "Filter in_eavs_56 for the Election Administration and Voting Survey."
        ),
        keys="state_fips",
    ),
    "us-counties": SimpleNamespace(
        title="U.S. counties and equivalents",
        description="Look up a county, independent city or other county equivalent by name or five-digit FIPS code.",
        row="One active county or equivalent in the 2022 Census geography of the 56 survey jurisdictions.",
        technical_notes=(
            "Connecticut uses nine planning regions. Their boundaries can cross former county lines. "
            "Follow county-succession for the history of affected codes."
        ),
        keys="county_fips",
    ),
}
COUNTY_ROSTER_LOOKUPS = [
    {"dataset": name, "fields": [field], "cardinality": "one-to-many"}
    for name, fields in (
        ("us-states", ("state_fips", "state_abbr")),
        ("us-counties", ("county_fips", "state_fips", "state_abbr")),
    )
    for field in fields
]
COUNTY_ROSTER_CONCEPTS = {
    ("us-states", "state_fips"): CONCEPT_STATE_FIPS,
    ("us-states", "state_abbr"): CONCEPT_STATE_ABBR,
    ("us-counties", "county_fips"): CONCEPT_COUNTY_FIPS_2022,
    ("us-counties", "state_fips"): CONCEPT_STATE_FIPS,
    ("us-counties", "state_abbr"): CONCEPT_STATE_ABBR,
}
# All three geography definitions have conceptKind identifier, including when used as foreign keys.
COUNTY_ROSTER_ATTRIBUTE_CONCEPTS: set[str] = set()
CENSUS = {"name": "U.S. Census Bureau", "url": "https://www.census.gov/library/reference/code-lists/ansi.html"}
COUNTY_ROSTER_PUBLISHERS = {
    "us-states": [CENSUS],
    "us-counties": [
        CENSUS,
        {
            "name": "U.S. Census Bureau (Connecticut planning regions)",
            "url": "https://www2.census.gov/geo/docs/reference/ct_change/ct_cou_to_cousub_crosswalk.txt",
        },
    ],
}
COUNTY_ROSTER_RELATIONSHIPS = [
    {
        "id": f"urn:refspec:rel:us-counties:{field}:local:{target}",
        "source": {"dataset": "us-counties", "paths": [[{"field": field}]]},
        "target": {"dataset": target, "paths": [[{"field": field}]]},
        "match": "equal",
        "nulls": "reject",
        "scope": "same_release",
        "meaning": meaning,
        **rules,
    }
    for field, target, meaning, rules in (
        (
            "state_fips",
            "us-states",
            "Open the state or area that contains this county.",
            {"cardinality": "many_to_one", "resolution": "required"},
        ),
        (
            "county_fips",
            "county-succession",
            "Open the change history when this code appears in a Census notice.",
            {"cardinality": "one_to_one", "resolution": "unresolved_allowed", "unresolvedReason": "scope_boundary"},
        ),
    )
]

_STATE_FIPS = "Two-digit Census FIPS code for the state or area, including any leading zero."
_STATE_ABBR = "Two-letter Census abbreviation for the state or area."
_DIGEST = "SHA-256 of the uncompressed Census source that supplied this row's code and name."
COUNTY_ROSTER_COLUMNS = {
    "us-states": {
        "state_fips": _STATE_FIPS,
        "state_abbr": _STATE_ABBR,
        "state_name": "Name as the Census Bureau prints it in the state file or companion table.",
        "state_ns": "Eight-digit Geographic Names Information System code, when the Census file supplies one.",
        "jurisdiction_kind": "State, district, territory, freely associated state or minor outlying islands.",
        "ocd_id": "Open Civic Data division ID for a survey jurisdiction. Other areas have no assigned ID here.",
        "in_eavs_56": "True for the 50 states, DC and five territories in the Election Administration and Voting Survey.",
        "source_vintage": "Census reference year for the state code list.",
        "source_sha256": _DIGEST,
    },
    "us-counties": {
        "county_fips": "Five-digit 2022 FIPS code combining the two-digit state and three-digit county codes.",
        "state_fips": _STATE_FIPS,
        "state_abbr": _STATE_ABBR,
        "county_name": "Census name with its area type, such as Fairfax County or Alexandria city.",
        "county_name_full": "County name followed by the full name of its state or area.",
        "county_ns": "Eight-digit Geographic Names Information System code, when the county file supplies one.",
        "class_fp": "Census CLASSFP for the county or equivalent. The Connecticut crosswalk gives only town classes.",
        "vintage": "County geography reference year. The 2022 codes use Connecticut planning regions.",
        "is_ct_planning_region": "True for the nine Connecticut regions that replaced the former counties.",
        "is_independent_city": "True exactly when the Census county class is C7.",
        "is_territory": "True for areas in American Samoa, Guam, the Northern Mariana Islands, Puerto Rico or the U.S. Virgin Islands.",
        "in_county_succession": "True when the county code occurs in the separate history of county changes.",
        "source_id": "Identifies the national county file or the Connecticut planning region crosswalk.",
        "source_sha256": _DIGEST,
    },
}


def _text(name, *, nullable=False):
    return pa.field(name, pa.string(), nullable=nullable)


def _flag(name):
    return pa.field(name, pa.bool_(), nullable=False)


_SCHEMAS = {
    "us-states": pa.schema(
        [
            _text("state_fips"),
            _text("state_abbr"),
            _text("state_name"),
            _text("state_ns", nullable=True),
            _text("jurisdiction_kind"),
            _text("ocd_id", nullable=True),
            _flag("in_eavs_56"),
            _text("source_vintage"),
            _text("source_sha256"),
        ]
    ),
    "us-counties": pa.schema(
        [
            _text("county_fips"),
            _text("state_fips"),
            _text("state_abbr"),
            _text("county_name"),
            _text("county_name_full"),
            _text("county_ns", nullable=True),
            _text("class_fp", nullable=True),
            _text("vintage"),
            _flag("is_ct_planning_region"),
            _flag("is_independent_city"),
            _flag("is_territory"),
            _flag("in_county_succession"),
            _text("source_id"),
            _text("source_sha256"),
        ]
    ),
}


def county_roster_tables() -> dict[str, pa.Table]:
    """Materialize both rosters from the same verified inputs, preserving leading zeros."""
    return {name: pa.Table.from_pylist(rows, schema=_SCHEMAS[name]) for name, rows in build_rosters().items()}
