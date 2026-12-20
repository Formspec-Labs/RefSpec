"""An FH component can have a Regulations.gov identity without its own FR record."""

import json
from dataclasses import replace

import pyarrow.parquet as pq
import pytest

from refspec.atlas.agency_projection import agency_registry_view_digest
from refspec.atlas.agency_registry_codes import component_rows
from refspec.atlas.parquet_view import _derived_inputs, build_agency_registry_view
from tools import build_agency_registry_view as tool
from tools import independent_agency_codes


def test_component_and_legacy_tables(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    assert tool.build_view(old, schema_version="1.7") == tool.LEGACY_1_7_MANIFEST_SHA256
    assert tool.build_view(new, schema_version="1.8", deep_verify=True) == tool.LEGACY_1_8_MANIFEST_SHA256
    assert independent_agency_codes.check(new, tool.LEGACY_1_8_MANIFEST_SHA256) == []
    before, after = (json.loads((path / "view-manifest.json").read_bytes()) for path in (old, new))
    assert before["members"] == after["members"][:-1]
    assert before["viewId"] != after["viewId"]
    member = after["members"][-1]
    assert member["role"] == "agencyRegistryComponents"
    component, = pq.read_table(new / member["path"]).to_pylist()
    assert component["resource_iri"] == "urn:ref:federal-hierarchy-org:500044551"
    assert component["regulations_gov_code"] == "CISA"
    assert component["parent"] == "urn:ref:federal-register-agency:227"
    assert component["former_name"] == "National Protection and Programs Directorate"
    assert component["renamed_on"] == "2018-11-16"
    assert component["source_sha256"] == "sha256:7805546da7b8bac4091a88a962c8e56b6138eade6203db25a54e44493f595283"
    assert not {"fr_id", "slug"}.intersection(component)


def test_refuse_changed_component_relationship_or_statute():
    rosters = tool.load_rosters()
    _, projection = _derived_inputs(rosters, "1.8")
    view = build_agency_registry_view(tool.build_release(rosters, schema_version="1.8"))
    assert view.aliases
    alias, = (row for row in view.aliases if row["target"] == "urn:ref:federal-hierarchy-org:500044551")
    record, = alias["records"]
    for change, error in [
        ({"fr_resource": "urn:ref:federal-register-agency:127"}, "identity or parent"),
        ({"records": [{**record, "passage": "changed"}]}, "redesignation"),
    ]:
        aliases = tuple({**row, **change} if row == alias else row for row in view.aliases)
        digest = agency_registry_view_digest(view.bridges, view.events, view.non_emissions, view.coverage, aliases)
        with pytest.raises(ValueError, match=error):
            component_rows(rosters, projection, replace(view, aliases=aliases, digest=digest))
