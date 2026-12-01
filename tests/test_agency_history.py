from datetime import date

from refspec.atlas.agency_history import agency_history


def test_doe_rename_and_symbol_are_dated_separately():
    assert agency_history(140, as_of=date(1998, 10, 6)) == []
    assert [f["kind"] for f in agency_history(140, as_of=date(1998, 10, 7))] == ["rename"]
    assert agency_history(140, as_of=date(1998, 10, 28))[-1]["kind"] == "routing_symbol_documented"


def test_idca_transfers_and_preservation_keep_distinct_recipients():
    funds, oversight, delegation = agency_history(258)
    assert (funds["recipientAgency"], oversight["recipientAgency"]) == (476, 6)
    assert delegation["recipient"] is None
    assert delegation["delegationSource"]["sha256"].startswith("sha256:")


def test_mines_lookup_preserves_both_land_management_transfers():
    assert len(agency_history(290, as_of=date(1996, 1, 18))) == 1
    transfers = agency_history(290, as_of=date(1996, 3, 12))
    assert [row["recipientAgency"] for row in transfers] == [212, 275, 275]
    assert len({row["function"] for row in transfers}) == 3
    assert agency_history(290)[-1]["recipient"] is None
    assert agency_history(999999) == []
