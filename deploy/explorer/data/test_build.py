import build
import pytest


def test_verified_headings_change_the_explorer_version(tmp_path, monkeypatch):
    verified = tmp_path / "verified-headings.tsv"
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14240\n")
    monkeypatch.setattr(build, "VERIFIED", verified)
    before = build.build_version({}, [])
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14241\n")
    assert build.build_version({}, []) != before


@pytest.mark.parametrize("evidence", ["AGENCY_MATCHES", "PLACE_MATCHES"])
def test_adding_or_changing_an_entity_link_changes_the_explorer_version(tmp_path, monkeypatch, evidence):
    original = getattr(build, evidence)
    path = tmp_path / original.name
    header, first, *_ = original.read_text().splitlines()
    monkeypatch.setattr(build, evidence, path)
    path.write_text(header + "\n")
    empty = build.build_version({}, [])
    path.write_text(f"{header}\n{first}\n")
    one = build.build_version({}, [])
    path.write_text(f"{header}\n{first} (rechecked)\n")
    assert len({empty, one, build.build_version({}, [])}) == 3
