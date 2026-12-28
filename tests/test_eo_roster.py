"""The Executive Order existence oracle: the window split, and what it protects.

Pin tests hold the roster to ``eo_roster._ROSTER_PIN`` and require drift to refuse loudly;
coherence tests construct :class:`~refspec.registry.eo_roster.EoVerdict` directly and hold every
rejected shape (a window not containing its number, a source that never saw it, an ``absent``
outside the one absent-capable dense window, a reason that contradicts its window); load-time
evidence tests re-measure the absence authority on every load; and specimen tests pin real orders
(8284 exists and is flagged, 9397 unknown never absent, 12866 sourced to the Wayback gap closure,
the three out-of-series numbers unknown). Measurement tests reproduce the corpus-wide numbers over
a census bound by its own committed digest and hold the re-derivation ceremony's diff report to its
named deltas.
"""

from __future__ import annotations

import csv
import hashlib
import inspect
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType

import pytest

from refspec.registry import citation_grammar, eo_roster, hand_validated_interpretations
from refspec.registry.eo_roster import (
    _ROSTER_PIN,
    ABSENT_CAPABLE,
    CANDIDATE_REJECTION_REASONS,
    EO_ROSTER_ARTIFACT,
    FR_API_DENSE_MAX,
    FR_API_WINDOW,
    NARA_CODIFICATION_WINDOW,
    NARA_DISPOSITION_WINDOW,
    UNKNOWN_REASONS,
    VERDICTS,
    WINDOWS,
    EoCandidateCheck,
    EoRosterOracle,
    EoVerdict,
    is_valid_eo_candidate,
    window_for,
)
from tools import eo_roster_audit, registry_real_data_pytest_plugin, verify_registry_audit

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_HOME = ROOT / EO_ROSTER_ARTIFACT
ROSTER_PATH = EVIDENCE_HOME / "derived" / "roster.csv"
INV_EO = ROOT / "research/evidence/investigations-2026-08-24/inv-eo"


def oracle() -> EoRosterOracle:
    return EoRosterOracle.from_repository(ROOT)


def _manifested_rows(path: Path, manifest: Path, root: Path) -> list[dict[str, str]]:
    """Rows of a CSV whose bytes match the digest its manifest committed.

    Checked against ``inv-eo/derived/MANIFEST-sha256.csv`` so an edited census cannot quietly
    re-state what this suite claims to have measured.
    """

    relative = str(path.relative_to(root))
    expected = {
        row["relative_path"]: (int(row["bytes"]), row["sha256"])
        for row in csv.DictReader(manifest.open(newline=""))
    }
    assert relative in expected, f"{relative} is not manifested; it is not evidence this test may read"
    payload = path.read_bytes()
    assert (len(payload), hashlib.sha256(payload).hexdigest()) == expected[relative], (
        f"{relative} drifted from the digest its manifest committed"
    )
    return list(csv.DictReader(payload.decode("utf-8").splitlines()))


def _write_roster(path: Path, rows: list[tuple[int, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["eo_number", "window", "source"])
        for eo_number, window, source in rows:
            writer.writerow([eo_number, window, source])


#: A miniature of the real window layout: one affirm-only window and one
#: absent-capable one, small enough that a test can write every row.
_SYNTHETIC_WINDOWS = MappingProxyType({"nara_codification": (9, 99), "fr_api": (200, 205)})


def _synthetic_oracle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rows: list[tuple[int, str, str]],
    *,
    windows: MappingProxyType | None = None,
    verify_density: bool = True,
) -> EoRosterOracle:
    """An oracle bound to a throwaway roster, with the declared windows and source ranges miniaturised.

    The real roster cannot exercise ``verdict``'s branches -- its sparse windows span twelve
    thousand numbers and its dense one has no holes, which is exactly what
    :func:`~refspec.registry.eo_roster._verify_density` verifies -- so ``verify_density`` is the
    one switch a test may throw to reach the `absent` branch.
    """

    directory = tmp_path / "synthetic"
    roster = directory / "derived" / "roster.csv"
    _write_roster(roster, rows)
    monkeypatch.setattr(
        eo_roster, "_ROSTER_PIN", f"sha256:{hashlib.sha256(roster.read_bytes()).hexdigest()}"
    )
    monkeypatch.setattr(eo_roster, "WINDOWS", windows or _SYNTHETIC_WINDOWS)
    ranges: dict[str, tuple[int, int]] = {}
    for number, _, source in rows:
        low, high = ranges.get(source, (number, number))
        ranges[source] = (min(low, number), max(high, number))
    monkeypatch.setattr(eo_roster, "SOURCE_RANGES", MappingProxyType(ranges))
    if not verify_density:
        monkeypatch.setattr(eo_roster, "_verify_density", lambda rows: None)
    return EoRosterOracle.from_directory(directory)


# --------------------------------------------------------------------------- #
# Pin tests
# --------------------------------------------------------------------------- #


def test_the_pinned_roster_matches_its_stated_digest() -> None:
    digest = f"sha256:{hashlib.sha256(ROSTER_PATH.read_bytes()).hexdigest()}"
    assert digest == _ROSTER_PIN


def test_from_repository_verifies_and_binds() -> None:
    bound = oracle()
    bound.verify()  # must not raise
    assert bound.directory == EVIDENCE_HOME


def test_the_roster_is_parsed_from_the_very_bytes_that_were_hashed() -> None:
    """A verifier that hands back a path invites a second read of bytes the digest never vouched for.

    The race is unobservable in a deterministic test, so the shape that makes it impossible is
    pinned instead: the verifier returns the buffer and the loader must not re-open the file.
    """

    payload = eo_roster._verify_pinned_roster(EVIDENCE_HOME)
    assert isinstance(payload, bytes)
    assert hashlib.sha256(payload).hexdigest() == _ROSTER_PIN.removeprefix("sha256:")
    loader = inspect.getsource(EoRosterOracle.__dict__["_rows"].func)
    assert "read_bytes" not in loader and "open(" not in loader, (
        "the roster loader must parse the verified buffer, never re-open the file it hashed"
    )


@pytest.fixture(scope="module")
def eo_replay_proof(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Qualify the archived publisher inputs through a fresh production roster load."""
    proof, replayed_roster = eo_roster_audit.replay_archive(ROOT, tmp_path_factory.mktemp("eo-archive") / "replay")
    assert ROSTER_PATH.resolve() == ROSTER_PATH
    oracle_reader = oracle()
    verify_pinned = eo_roster._verify_pinned_roster
    loads = []

    def observe_load(directory: Path) -> bytes:
        payload = verify_pinned(directory)
        assert payload == replayed_roster, "runtime roster differs from the replayed roster"
        path = directory / eo_roster._ROSTER_FILE
        loads.append({"localPath": path.relative_to(ROOT).as_posix(), **eo_roster_audit.fingerprint(payload)})
        return payload

    rows = list(csv.DictReader(replayed_roster.decode("utf-8").splitlines()))
    assert len(rows) == eo_roster_audit.ROSTER_ROWS
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(eo_roster, "_verify_pinned_roster", observe_load)
        for row in rows:
            verdict = oracle_reader.verdict(int(row["eo_number"]))
            assert (verdict.verdict, verdict.window, verdict.source) == ("exists", row["window"], row["source"])
    assert len(loads) == 1 and loads[0]["localPath"] == eo_roster_audit.ROSTER.as_posix()
    return {**proof, "readerRead": loads[0], "verdictRows": len(rows)}


def test_raw_replay_matches_the_roster_bytes_parsed_by_the_reader(eo_replay_proof, pytestconfig) -> None:
    pytestconfig.stash[registry_real_data_pytest_plugin.EO_ROSTER_REPLAY] = eo_replay_proof


def test_replay_will_not_write_inside_the_archive() -> None:
    with pytest.raises(ValueError, match="outside the evidence archive"):
        eo_roster_audit.replay_archive(ROOT, EVIDENCE_HOME / "derived")


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("sourceReads", {}, "raw reads differ"),
        ("outputs", {}, "six pinned derived outputs"),
        ("readerRead", {"localPath": "alternate/roster.csv"}, "canonical roster"),
        ("readerRead", {"sha256": "sha256:" + "f" * 64}, "canonical roster"),
        ("verdictRows", 1, "no measured runtime roster verdicts"),
    ],
)
def test_registry_gate_refuses_detached_eo_replay(eo_replay_proof, field, replacement, message) -> None:
    """A reader call needs the same raw replay and canonical buffer in its receipt."""
    source_manifest = verify_registry_audit.load_source_manifest(verify_registry_audit.DEFAULT_SOURCE_MANIFEST, ROOT)
    row = next(row for row in source_manifest["modules"] if row["module"] == eo_roster_audit.MODULE)
    receipts = {
        "format": "refspec-registry-execution-receipts/v1",
        "modules": [{
            "module": eo_roster_audit.MODULE,
            "executions": [{"function": "EoRosterOracle.verdict", "shape": "EoVerdict", "sample": {"eo_number": 8284}}],
            "eoRosterReplay": {**eo_replay_proof, field: replacement},
        }],
    }
    assert any(message in failure for failure in verify_registry_audit.execution_receipt_failures(
        {"modules": [row]}, receipts
    ))


def test_a_drifted_roster_refuses_loudly_and_names_itself(tmp_path: Path) -> None:
    directory = tmp_path / "drifted"
    (directory / "derived").mkdir(parents=True)
    (directory / "derived" / "roster.csv").write_bytes(ROSTER_PATH.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="pinned EO roster drifted"):
        EoRosterOracle.from_directory(directory)
    # And nothing loads through the bare, unverified dataclass either.
    with pytest.raises(ValueError, match="drifted"):
        _ = EoRosterOracle(directory=directory).verdict(1)


# --------------------------------------------------------------------------- #
# EoVerdict coherence: every rejected construction
# --------------------------------------------------------------------------- #


def test_verdict_rejects_an_undeclared_value() -> None:
    with pytest.raises(ValueError, match="undeclared verdict"):
        EoVerdict(1000, "maybe", "nara_codification")


def test_unknown_must_name_its_reason_and_nothing_else_may() -> None:
    with pytest.raises(ValueError, match="names its coverage gap"):
        EoVerdict(1000, "unknown", "nara_codification")  # no reason
    with pytest.raises(ValueError, match="names its coverage gap"):
        EoVerdict(1000, "exists", "nara_codification", reason="nara_window_miss")


def test_unknown_reason_must_be_declared() -> None:
    with pytest.raises(ValueError, match="undeclared unknown reason"):
        EoVerdict(1, "unknown", None, reason="because I said so")


def test_exists_and_absent_must_name_a_real_window() -> None:
    with pytest.raises(ValueError, match="must name the window"):
        EoVerdict(1000, "exists", None)
    with pytest.raises(ValueError, match="undeclared window"):
        EoVerdict(1000, "absent", "some_other_window")


def test_a_window_must_contain_the_number_it_authorizes() -> None:
    """An `exists` tagged to a window that does not contain its number is incoherent.

    The 32 gap rows carried exactly the EO 12866/``nara_codification`` label before this check, so a
    caller reading "which window vouched for this" got a window whose top is 12,667; the coherent
    ``nara_disposition`` form loads.
    """

    with pytest.raises(ValueError, match="does not contain EO 12866"):
        EoVerdict(12_866, "exists", "nara_codification", source="gap-closure-wayback")
    # The coherent form of the same row loads.
    EoVerdict(12_866, "exists", "nara_disposition", source="gap-closure-wayback")


def test_absent_is_only_ever_the_fully_dense_window() -> None:
    """The whole design constraint in one invariant: a sparse window's miss

    structurally cannot become `absent`, even by constructing the dataclass
    directly.
    """

    with pytest.raises(ValueError, match="fully-dense fr_api window"):
        EoVerdict(1000, "absent", "nara_codification")
    with pytest.raises(ValueError, match="fully-dense fr_api window"):
        EoVerdict(12_700, "absent", "nara_disposition")
    EoVerdict(13_000, "absent", "fr_api")  # must not raise


def test_exists_must_name_a_source_and_only_exists_carries_one() -> None:
    with pytest.raises(ValueError, match="must name the capture that witnessed"):
        EoVerdict(1000, "exists", "nara_codification")
    with pytest.raises(ValueError, match="only an exists verdict carries a roster source"):
        EoVerdict(13_000, "absent", "fr_api", source="fr-api")
    with pytest.raises(ValueError, match="only an exists verdict carries a roster source"):
        EoVerdict(1, "unknown", None, reason="outside_known_windows", source="fr-api")


def test_an_exists_source_must_be_declared_and_must_reach_the_number() -> None:
    """A capture vouches for the range it actually saw, and no further.

    ``nara-disposition-1939`` is one calendar year's table (8,031-8,316), so an undeclared source or
    a witness to EO 12,000 is refused rather than publishing an existence claim nothing supports.
    """

    with pytest.raises(ValueError, match="undeclared roster source"):
        EoVerdict(1000, "exists", "nara_codification", source="a-source-nobody-declared")
    with pytest.raises(ValueError, match="witnesses 8031-8316 and cannot vouch for EO 12000"):
        EoVerdict(12_000, "exists", "nara_codification", source="nara-disposition-1939")
    EoVerdict(8_284, "exists", "nara_codification", source="nara-disposition-1939")  # must not raise


def test_a_reason_must_agree_with_the_window() -> None:
    with pytest.raises(ValueError, match="names a miss inside an affirm-only window"):
        EoVerdict(13_000, "unknown", "fr_api", reason="nara_window_miss")
    with pytest.raises(ValueError, match="names a miss inside an affirm-only window"):
        EoVerdict(1, "unknown", None, reason="nara_window_miss")
    with pytest.raises(ValueError, match="outside_known_windows cannot describe EO 1000"):
        EoVerdict(1000, "unknown", None, reason="outside_known_windows")


# --------------------------------------------------------------------------- #
# Window behaviour (synthetic roster; exercises every branch)
# --------------------------------------------------------------------------- #


def test_a_window_hit_is_exists_and_carries_its_source(tmp_path, monkeypatch) -> None:
    rows = [(n, "fr_api", "fr-api") for n in range(200, 206)]
    bound = _synthetic_oracle(tmp_path, monkeypatch, rows)
    assert bound.verdict(203) == EoVerdict(203, "exists", "fr_api", source="fr-api")


def test_sparse_window_miss_is_unknown_never_absent(tmp_path, monkeypatch) -> None:
    """The whole point of the window split: an EMPTY sparse window must still

    never mint `absent` -- 34.7% density means most misses are coverage holes.
    """

    rows = [(n, "fr_api", "fr-api") for n in range(200, 206)]
    bound = _synthetic_oracle(tmp_path, monkeypatch, rows)
    for number in (9, 50, 99):
        verdict = bound.verdict(number)
        assert verdict.verdict == "unknown"
        assert verdict.window == "nara_codification"
        assert verdict.reason == "nara_window_miss"


def test_outside_every_window_is_unknown_with_a_different_reason(tmp_path, monkeypatch) -> None:
    rows = [(n, "fr_api", "fr-api") for n in range(200, 206)]
    bound = _synthetic_oracle(tmp_path, monkeypatch, rows)
    for number in (1, 8, 100, 199, 206, 99_999):
        verdict = bound.verdict(number)
        assert verdict.verdict == "unknown"
        assert verdict.window is None
        assert verdict.reason == "outside_known_windows"


def test_a_hole_in_the_dense_window_is_absent_but_only_past_the_load_guard(
    tmp_path, monkeypatch
) -> None:
    """`absent` and the density guard are two halves of one claim.

    A hole in the absent-capable window is what licenses `absent` and exactly what
    :func:`~refspec.registry.eo_roster._verify_density` refuses to load -- a roster that no longer
    fills its declared dense window has a declaration to fix, not an absence to publish. The branch
    is unreachable on any roster that loads today; reaching it takes deliberately switching the
    guard off, and a human re-pins before it is ever said.
    """

    rows = [(n, "fr_api", "fr-api") for n in (200, 201, 202, 204, 205)]
    with pytest.raises(ValueError, match="claims to be fully dense"):
        _synthetic_oracle(tmp_path, monkeypatch, rows).verdict(203)

    bound = _synthetic_oracle(tmp_path, monkeypatch, rows, verify_density=False)
    assert bound.verdict(203) == EoVerdict(203, "absent", "fr_api")


def test_a_roster_row_whose_window_does_not_contain_it_refuses_to_load(tmp_path, monkeypatch) -> None:
    rows = [(n, "fr_api", "fr-api") for n in range(200, 206)] + [(50, "fr_api", "fr-api")]
    with pytest.raises(ValueError, match="names window 'fr_api', which does not contain it"):
        _synthetic_oracle(tmp_path, monkeypatch, rows).verdict(50)


def test_a_source_range_wider_than_the_roster_attains_refuses_to_load(tmp_path, monkeypatch) -> None:
    """A declared range is a measurement, so it cannot be quietly widened.

    Widening one would wave numbers through :class:`EoVerdict`'s source check on a declaration rather
    than a capture.
    """

    rows = [(n, "fr_api", "fr-api") for n in range(200, 206)]
    bound = _synthetic_oracle(tmp_path, monkeypatch, rows)
    monkeypatch.setattr(eo_roster, "SOURCE_RANGES", MappingProxyType({"fr-api": (1, 99_999)}))
    with pytest.raises(ValueError, match="a declared range must be measured, not chosen"):
        _ = EoRosterOracle(directory=bound.directory).verdict(203)


def test_windows_are_declared_disjoint_and_ordered() -> None:
    spans = list(WINDOWS.values())
    assert spans == sorted(spans)
    for (_, high), (low, _) in pairwise(spans):
        assert high < low, "declared windows must not overlap"
    assert WINDOWS["nara_codification"] == NARA_CODIFICATION_WINDOW
    assert WINDOWS["nara_disposition"] == NARA_DISPOSITION_WINDOW
    assert WINDOWS["fr_api"] == FR_API_WINDOW
    assert ABSENT_CAPABLE == {"fr_api"}
    assert set(UNKNOWN_REASONS) == {"nara_window_miss", "outside_known_windows"}
    assert set(VERDICTS) == {"exists", "absent", "unknown"}
    assert window_for(8_284) == "nara_codification"
    assert window_for(FR_API_DENSE_MAX + 1) is None


# --------------------------------------------------------------------------- #
# The absence bound is evidence, not the grammar's ceiling
# --------------------------------------------------------------------------- #


def test_the_dense_windows_upper_bound_is_the_rosters_own_measurement() -> None:
    """``FR_API_DENSE_MAX`` restates the pinned roster, not a constant elsewhere.

    Read straight off the roster file so a re-pin that moves the FR-API capture's top without moving
    the declaration breaks.
    """

    rows = list(csv.DictReader(ROSTER_PATH.read_bytes().decode("utf-8").splitlines()))
    fr_api_numbers = {int(row["eo_number"]) for row in rows if row["source"] == "fr-api"}
    assert max(fr_api_numbers) == FR_API_DENSE_MAX
    assert FR_API_WINDOW == (12_890, FR_API_DENSE_MAX)
    on_roster = {int(row["eo_number"]) for row in rows}
    assert set(range(*FR_API_WINDOW)) | {FR_API_WINDOW[1]} <= on_roster, "the dense window has a hole"


def test_the_grammar_ceiling_cannot_hand_this_oracle_absence_authority() -> None:
    """Finding 2's guard, held at the seam it would actually fail at.

    ``FR_API_WINDOW``'s top once tracked ``citation_grammar.EO_HIGHEST_KNOWN``, so a source edit
    advancing that constant would have made ``verdict(14421)`` answer `absent` on evidence this
    module never saw; the namespace must carry no grammar ceiling under any spelling, and a number
    above the measured bound must answer ``unknown``. The failure mode is a source edit, not a
    runtime value (both spellings evaluate once at import), so what is held is the coupling itself;
    today's equality of the two values is a measured coincidence, not a requirement.
    """

    leaked = {"citation_grammar", "EO_HIGHEST_KNOWN"} & set(vars(eo_roster))
    assert not leaked, (
        f"the oracle must not read the grammar's ceiling, but its namespace carries {sorted(leaked)}; "
        f"the two values coincide today by measurement, and nothing may assert that they must"
    )
    assert citation_grammar.EO_HIGHEST_KNOWN > FR_API_DENSE_MAX, (
        "the grammar ceiling now carries 2027 headroom past the pinned FR API dense window "
        "(EO 14444 signed 2026-12-11, FR Doc. 2026-25792; ceiling 14,700), while this oracle "
        "stays bounded by its own measured dense max"
    )
    verdict = oracle().verdict(FR_API_DENSE_MAX + 1)
    assert verdict.verdict == "unknown"
    assert verdict.reason == "outside_known_windows"


def test_todays_dense_window_has_no_misses_at_all() -> None:
    """The measurement behind "absent is currently unreachable".

    Every integer the absent-capable window covers is on the roster, so no ``verdict`` call in that
    range can take the `absent` branch -- the reason the wiring spec predicts zero flipped rows.
    """

    bound = oracle()
    low, high = FR_API_WINDOW
    assert all(bound.verdict(number).verdict == "exists" for number in range(low, high + 1))


# --------------------------------------------------------------------------- #
# Specimen tests against the real pinned roster
# --------------------------------------------------------------------------- #


def test_eo_8284_exists_and_is_flagged_never_corrected() -> None:
    """The finding this lane was sent back for.

    EO 8284's per-order NARA route serves a "Page Not Found", but NARA's 1939 disposition table lists
    it ("Prescribing the Duties of the Librarian Emeritus of the Library of Congress", signed
    1939-11-13, 4 FR 4603), so the verdict is `exists` sourced to that table. The hand-validated
    flag survives -- the corpus row is still doubted on relevance, adjudicated elsewhere -- and
    rides alongside the verdict, never instead of it.
    """

    bound = oracle()
    verdict = bound.verdict(8284)
    assert verdict.verdict == "exists"
    assert verdict.window == "nara_codification"
    assert verdict.source == "nara-disposition-1939"

    flag = bound.flag_for(8284)
    assert flag is not None
    assert flag.disposition == "flag"
    assert flag.interpreted_value is None
    assert any("8248" in witness.shows for witness in flag.witnesses)


def test_eo_9397_amendment_chain_endpoint_is_unknown_not_absent() -> None:
    """Cross-lane negative fixture: EO 9397 (1943, the order that created Social Security numbers).

    A real, famous, unambiguously existing order inside the sparse NARA window but not on the roster
    must read `unknown`, never `absent` -- the failure the window split exists to prevent.
    """

    verdict = oracle().verdict(9397)
    assert verdict.verdict == "unknown"
    assert verdict.window == "nara_codification"
    assert verdict.reason == "nara_window_miss"


def test_eo_12866_exists_sourced_to_the_wayback_only_gap_closure() -> None:
    """Regulatory Planning and Review (1993) resolves only from a Wayback capture of a now-dead NARA page.

    ``source`` names that durability profile so a caller can tell it from a live page's, and
    ``window`` names the gap-closure window that contains it rather than the codification window
    that does not.
    """

    verdict = oracle().verdict(12_866)
    assert verdict.verdict == "exists"
    assert verdict.window == "nara_disposition"
    assert verdict.source == "gap-closure-wayback"


def test_eo_8248_exists_and_carries_no_flag() -> None:
    """The flag's named candidate is an ordinary `exists`: the flag names only 8284 and never leaks onto 8248."""

    verdict = oracle().verdict(8248)
    assert verdict.verdict == "exists"
    assert oracle().flag_for(8248) is None


@pytest.mark.parametrize("number", [20450, 21600, 23891])
def test_already_out_of_series_numbers_are_unknown_not_a_crash(number: int) -> None:
    """These three exceed the roster's ceiling and are already False under ``_SeriesCalendar.eo_in_known_series``.

    The oracle agrees they are not resolvable by the same "outside every window" reason as anything
    above the ceiling, not by re-deriving a second opinion about the ceiling. Called on an instance,
    because the wiring spec turns ``eo_in_known_series`` into an oracle-consulting instance method
    and a class-level call site would raise TypeError.
    """

    from refspec.registry.unified_agenda_parquet import _SeriesCalendar

    verdict = oracle().verdict(number)
    assert verdict.verdict == "unknown"
    assert verdict.reason == "outside_known_windows"
    assert _SeriesCalendar.build(None).eo_in_known_series(str(number)) is False


def test_a_pre_1929_cited_number_is_unknown_with_no_special_casing_needed() -> None:
    """EO 1205 (cited 202204-202404) pre-dates the NARA disposition-table era; the window split alone
    yields ``unknown``.
    """

    verdict = oracle().verdict(1205)
    assert verdict.verdict == "unknown"
    assert verdict.reason == "nara_window_miss"


# --------------------------------------------------------------------------- #
# flag_for: what it will and will not hand back
# --------------------------------------------------------------------------- #


def test_flag_for_returns_none_when_no_flag_is_recorded() -> None:
    """Documented, not incidental: ``None`` means no hand-validated flag is recorded for this number."""

    assert EoRosterOracle.flag_for(13_000) is None
    with pytest.raises(hand_validated_interpretations.NotReviewed):
        hand_validated_interpretations.lookup("13000")


def test_flag_for_refuses_to_hand_back_a_correction(monkeypatch) -> None:
    """A correction reaching a caller through ``flag_for`` would arrive under a label promising not to substitute.

    The table already carries a correction row (for a Federal Register document number), so this is
    not hypothetical; only the key differs.
    """

    correction = hand_validated_interpretations.lookup("E5-2394")
    assert correction.disposition == "correction"
    monkeypatch.setattr(hand_validated_interpretations, "lookup", lambda value: correction)
    with pytest.raises(
        hand_validated_interpretations.HandValidatedRegistryError, match="not a flag"
    ):
        EoRosterOracle.flag_for(8284)


def test_a_flag_row_cannot_be_constructed_as_a_correction() -> None:
    """The type itself refuses, not just today's row: a "flag" disposition carrying interpreted_value is a shape error.

    No future edit to the 8284 row can smuggle a correction in without a loud, reviewable disposition
    change, which ``flag_for`` then refuses to serve.
    """

    with pytest.raises(hand_validated_interpretations.HandValidatedRegistryError, match="must not assert"):
        hand_validated_interpretations.Interpretation(
            source_value="8284",
            context="test",
            disposition="flag",
            witnesses=(hand_validated_interpretations.Witness(path="README.md", shows="exists"),),
            reviewer="test",
            reviewed_at="2026-08-31",
            interpreted_value="8248",
        )


# --------------------------------------------------------------------------- #
# Measurement tests: the module against the corpus's own census
# --------------------------------------------------------------------------- #


def test_measured_against_the_cited_eo_census() -> None:
    """The corpus-wide numbers, reproduced from the shipped module over a census bound by its own committed digest.

    Neither an edited census nor a silent roster promotion can restate them: 391 citations / 19,011
    rows, 378 covered numbers / 18,954 rows, 10 unknown in range, the three out-of-series numbers,
    and no cited number reading ``absent``. The mined note predicted one number fewer (EO 8284,
    wrongly doubted on a route-level 404; see README.md).
    """

    bound = oracle()
    census = _manifested_rows(
        INV_EO / "derived/cited-eo-census.csv", INV_EO / "derived/MANIFEST-sha256.csv", INV_EO
    )
    row_count = {int(row["eo_number"]): int(row["row_count"]) for row in census}

    verdicts = {number: bound.verdict(number) for number in row_count}
    covered = [n for n, v in verdicts.items() if v.verdict == "exists"]
    unknown_in_range = [
        n for n, v in verdicts.items() if v.verdict == "unknown" and v.reason == "nara_window_miss"
    ]
    already_out_of_series = [
        n for n, v in verdicts.items() if v.verdict == "unknown" and v.reason == "outside_known_windows"
    ]

    assert len(census) == 391
    assert sum(row_count.values()) == 19_011
    assert len(covered) == 378
    assert sum(row_count[n] for n in covered) == 18_954
    assert len(unknown_in_range) == 10
    assert sum(row_count[n] for n in unknown_in_range) == 50
    assert sorted(already_out_of_series) == [20450, 21600, 23891]
    assert 8284 in covered, "EO 8284 is a real order; a route-level 404 never made it absent"
    assert all(n > FR_API_DENSE_MAX for n in already_out_of_series)
    assert not any(v.verdict == "absent" for v in verdicts.values()), (
        "no cited EO number should ever read absent -- the dense window's density is "
        "measured, and it has no holes for a cited number to fall into"
    )


def test_the_rederivation_ceremony_names_every_delta() -> None:
    """Holds the diff report to its claims: nothing lost, no unexplained additions, EO 8284 derived."""

    report = (EVIDENCE_HOME / "diff-report.txt").read_text()
    assert "match=False" not in report
    assert "0 mismatches" in report
    assert "lost=[]" in report
    assert "added, UNEXPLAINED (expect empty): []" in report
    assert "covers-theirs=True" in report
    assert "EO 8284: on the roster=True source=nara-disposition-1939" in report


def test_the_evidence_home_manifest_is_a_two_way_inventory() -> None:
    """Both directions, because one direction is not an inventory.

    A one-way check passes over a directory carrying an unlisted file -- the shape by which an
    unreviewed capture joins a sealed evidence home.
    """

    manifest_path = EVIDENCE_HOME / "MANIFEST-sha256.csv"
    rows = list(csv.DictReader(manifest_path.open(newline="")))
    assert rows

    listed = {row["relative_path"] for row in rows}
    on_disk = {
        str(path.relative_to(EVIDENCE_HOME))
        for path in EVIDENCE_HOME.rglob("*")
        if path.is_file() and path != manifest_path and "__pycache__" not in path.parts
    }
    assert listed == on_disk, (
        f"unlisted on disk: {sorted(on_disk - listed)}; listed but absent: {sorted(listed - on_disk)}"
    )

    for row in rows:
        payload = (EVIDENCE_HOME / row["relative_path"]).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == row["sha256"], row["relative_path"]
        assert len(payload) == int(row["bytes"]), row["relative_path"]


def test_the_pinned_raw_captures_back_the_8284_claim() -> None:
    """The captures read for content, not digests: the NARA table carries the order, the FR issue the signed text."""

    raw = EVIDENCE_HOME / "raw"
    nara = (raw / "nara-eo-1939.html").read_text(encoding="utf-8", errors="replace")
    assert '<a name="8283"></a>' in nara
    assert '<a name="8284"></a>' in nara
    assert '<a name="8285"></a>' in nara
    assert "Prescribing the Duties of the Librarian Emeritus of the Library of Congress" in nara
    assert "4 FR 4603, November 17, 1939" in nara

    import pypdf
    reader = pypdf.PdfReader(str(raw / "govinfo-FR-1939-11-17.pdf"))
    text = "".join(page.extract_text() or "" for page in reader.pages)
    assert "Librarian Emeritus" in text
    assert "November 13, 1939" in text


def test_the_capture_pins_agree_with_the_evidence_manifest() -> None:
    """The module restates two digests the evidence manifest also holds; this is the drift tripwire.

    The captures are provenance rather than a runtime input, but their URLs reach the audit
    manifest's ``declaredUrls`` because this module states them.
    """

    import csv

    from refspec.registry.eo_roster import (
        GOVINFO_FR_1939_11_17_CAPTURE,
        NARA_EO_1939_CAPTURE,
    )

    manifest = {
        row["relative_path"]: row
        for row in csv.DictReader((EVIDENCE_HOME / "MANIFEST-sha256.csv").read_text().splitlines())
    }
    for relative_path, pin in (
        ("raw/nara-eo-1939.html", NARA_EO_1939_CAPTURE),
        ("raw/govinfo-FR-1939-11-17.pdf", GOVINFO_FR_1939_11_17_CAPTURE),
    ):
        row = manifest[relative_path]
        assert pin.expected_sha256 == f"sha256:{row['sha256']}", relative_path
        assert pin.expected_byte_length == int(row["bytes"]), relative_path
        assert pin.source_url.startswith("https://"), relative_path


# --------------------------------------------------------------------------- #
# Roster-derived candidate validation & XML/file-path/span guards (PR-U2)
# --------------------------------------------------------------------------- #


def test_ref057_roster_bound_and_candidate_validation_preservation() -> None:
    """Honors REF-057: no ``FR_API_DENSE_MAX + 200`` ceiling or duplicate prose scanner; upper bound comes from ``max_eo``."""

    bound = oracle()
    assert {
        "DEFAULT_MAX_PLAUSIBLE_EO",
        "EO_PLAUSIBLE_HEADROOM",
        "EoProseCitation",
        "find_executive_order_citations",
        "citation_grammar",
        "EO_HIGHEST_KNOWN",
    } & set(vars(eo_roster)) == set()
    assert not hasattr(EoRosterOracle, "scan_text")
    assert not hasattr(EoRosterOracle, "max_plausible_number")
    assert bound.max_eo == FR_API_DENSE_MAX == 14_420

    # Every single entry on the pinned 6,147-row roster validates cleanly and preserves exact lookup semantics.
    rows = list(csv.DictReader(ROSTER_PATH.read_bytes().decode("utf-8").splitlines()))
    assert len(rows) == 6_147
    for sample_num in (9, 8284, 12866, 13563, 14420):
        check = bound.validate_candidate(sample_num)
        assert check.is_valid is True
        assert check.rejection_reason is None
        assert check.verdict == bound.verdict(sample_num)
    assert all(bound.is_valid_candidate(int(r["eo_number"])) for r in rows)

    # Sparse-window real order (9397) within [1, max_eo] remains valid with honest 'unknown' verdict.
    sparse_check = bound.validate_candidate(9397)
    assert sparse_check.is_valid is True
    assert sparse_check.verdict == EoVerdict(9397, "unknown", "nara_codification", reason="nara_window_miss")

    # Non-positive integers fail loudly with non_positive_number.
    for non_pos in (0, -1, "-5", "E.O. 0", "EO -12"):
        res = bound.validate_candidate(non_pos)
        assert res.is_valid is False
        assert res.rejection_reason == "non_positive_number"

    # 5-digit numbers above oracle.max_eo fail with above_roster_max while keeping honest 'unknown' verdict;
    # when oracle=None, no roster ceiling is invented.
    for above_roster in (14_421, 20_450, 21_600, 23_891):
        res = bound.validate_candidate(above_roster)
        assert res.is_valid is False
        assert res.rejection_reason == "above_roster_max"
        assert res.verdict == EoVerdict(above_roster, "unknown", None, reason="outside_known_windows")
        assert is_valid_eo_candidate(above_roster, oracle=bound) is False
        assert is_valid_eo_candidate(above_roster, oracle=None) is True

    # 6-7+ digit OCR/slug concatenations fail with implausible_digit_length both with and without an oracle.
    for concat_trap in (100_000, 1_165_492, "E.O. 1165492", "Executive Order 1165492"):
        res = bound.validate_candidate(concat_trap)
        assert res.is_valid is False
        assert res.rejection_reason == "implausible_digit_length"
        assert is_valid_eo_candidate(concat_trap, oracle=None) is False


def test_xml_file_path_homoglyph_leading_zero_span_and_type_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uniformly enforces type, span-bounds, leading-zero, ``_``, ``E0``, and >6-char path guards (F4/F5)."""

    bound = oracle()
    assert set(CANDIDATE_REJECTION_REASONS) == {
        "xml_or_file_path",
        "zero_homoglyph_or_malformed_label",
        "leading_zero",
        "non_positive_number",
        "implausible_digit_length",
        "above_roster_max",
        "absent_in_dense_window",
    }

    # Strict type guards reject bools, floats, None, and lists without silent int() truncation (F4.3).
    for bad_input in (True, False, 12866.003, 12866.0, None, [12866]):
        with pytest.raises(TypeError):
            bound.validate_candidate(bad_input)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            is_valid_eo_candidate(bad_input)  # type: ignore[arg-type]

    for path_trap in (
        r"\E043025.003.xml",
        r"G:\M\18\MISC\E043025.003.xml",
        "/archive/EO12866.pdf",
        "EO12866.xml",
        "E.O. 12866.003",
        "EO_12866",
    ):
        res = bound.validate_candidate(path_trap)
        assert res.is_valid is False, path_trap
        assert res.rejection_reason == "xml_or_file_path", path_trap

    # Uniform context checks across span=None and explicit span=(start, end) (F4.1, F4.2):
    assert bound.validate_candidate(43025, surrounding_text=r"G:\M\18\E043025.003.xml").rejection_reason == "xml_or_file_path"
    assert bound.validate_candidate(12866, surrounding_text=r"C:\files\EO12866.xml").rejection_reason == "xml_or_file_path"
    assert bound.validate_candidate(12866, surrounding_text="EO_12866").rejection_reason == "xml_or_file_path"
    assert bound.validate_candidate(12866, surrounding_text="EO_12866", span=(3, 8)).rejection_reason == "xml_or_file_path"
    assert (
        bound.validate_candidate(12866, surrounding_text=r"G:\M\18\MISC\EO12866", span=(15, 20)).rejection_reason
        == "xml_or_file_path"
    )
    assert (
        bound.validate_candidate(12866, surrounding_text=r"G:\M\18\MISC\EO 12866", span=(16, 21)).rejection_reason
        == "xml_or_file_path"
    )
    assert bound.validate_candidate(12866, surrounding_text="EO 012866").rejection_reason == "leading_zero"
    assert bound.validate_candidate(12866, surrounding_text="EO 012866", span=(0, 9)).rejection_reason == "leading_zero"
    assert bound.validate_candidate(12866, surrounding_text="EO 012866", span=(4, 9)).rejection_reason == "leading_zero"
    assert (
        bound.validate_candidate(12866, surrounding_text="E0 12866", span=(3, 8)).rejection_reason
        == "zero_homoglyph_or_malformed_label"
    )
    assert (
        bound.validate_candidate(12866, surrounding_text="E012866", span=(2, 7)).rejection_reason
        == "zero_homoglyph_or_malformed_label"
    )

    # Valid prose contexts (including English colons, HTML/XML <p> tags, and mixed clean+archive text).
    assert bound.validate_candidate(12866, surrounding_text="Authority: E.O. 12866.", span=(11, 21)).is_valid is True
    assert bound.validate_candidate(12866, surrounding_text="<p>Pursuant to E.O. 12866</p>", span=(15, 25)).is_valid is True
    assert bound.validate_candidate(12866, surrounding_text="Pursuant to E.O. 12866 (archived at /eo/12866.pdf).").is_valid is True

    # Out-of-bounds or malformed span raises loudly rather than failing open (F4.1).
    for bad_span in ((-1, 5), (0, 99), (4, 4), (6, 2)):
        with pytest.raises(ValueError, match="out of bounds"):
            bound.validate_candidate(12866, surrounding_text="E.O. 12866", span=bad_span)
    with pytest.raises(ValueError, match="requires surrounding_text"):
        bound.validate_candidate(12866, span=(0, 5))
    with pytest.raises(TypeError, match="tuple of ints"):
        bound.validate_candidate(12866, surrounding_text="E.O. 12866", span=(True, 5))  # type: ignore[arg-type]

    for homoglyph in ("E0 12866", "E043025", "eo 12866", "Romeo 12866", ""):
        res = bound.validate_candidate(homoglyph)
        assert res.is_valid is False, homoglyph
        assert res.rejection_reason == "zero_homoglyph_or_malformed_label", homoglyph

    for zero_padded in ("012866", "EO 012866", "Executive Order 043025"):
        res = bound.validate_candidate(zero_padded)
        assert res.is_valid is False, zero_padded
        assert res.rejection_reason == "leading_zero", zero_padded

    # Sentence-final period on a valid EO string is permitted.
    assert bound.validate_candidate("E.O. 12866.").is_valid is True

    # Dense-window hole is rejected as absent_in_dense_window.
    rows = [(n, "fr_api", "fr-api") for n in (200, 201, 202, 204, 205)]
    synth = _synthetic_oracle(tmp_path, monkeypatch, rows, verify_density=False)
    hole = synth.validate_candidate(203)
    assert hole.is_valid is False
    assert hole.rejection_reason == "absent_in_dense_window"

    with pytest.raises(ValueError, match="rejection_reason"):
        EoCandidateCheck(eo_number=12866, is_valid=True, rejection_reason="leading_zero")
    with pytest.raises(ValueError, match="undeclared candidate rejection reason"):
        EoCandidateCheck(eo_number=12866, is_valid=False, rejection_reason="bogus")
    with pytest.raises(ValueError, match="positive integer"):
        EoCandidateCheck(eo_number=0, is_valid=True, rejection_reason=None)

