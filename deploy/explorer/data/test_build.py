import build


def test_verified_headings_change_the_explorer_version(tmp_path, monkeypatch):
    verified = tmp_path / "verified-headings.tsv"
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14240\n")
    monkeypatch.setattr(build, "VERIFIED", verified)
    before = build.build_version({}, [])
    verified.write_text("heading\tmarc\tline\nsh2001008962\t150\t14241\n")
    assert build.build_version({}, []) != before
