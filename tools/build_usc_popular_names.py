#!/usr/bin/env python
"""Rebuild ``usc-popular-names.parquet`` from OLRC's Popular Name Tool by reading the flat elements its generator emits.

:mod:`refspec.registry.usc_act_index` carries the popular-names half of the act
index over byte-identically, so this is the missing reader for that document;
the expressions below are asserted against the captured bytes in
``research/evidence/usc-regeneration-2026-08-31/`` and the build reproduces the
frozen table rather than improving on it. Kinds are the tool's own vocabulary,
kept verbatim, and each follows a refusal rather than a guess: alias targets are
read only from a ``see``/``renamed`` construction (:data:`SEE_TARGET_RULE`), a
Statutes at Large place only from a ``cite``, and a ``usckey`` anchor only in
``title:section`` shape, so appendix keys like "18A:1" are quarantined; a name
stating several enacting acts is kept, counted, and never collapsed
(:data:`NAME_AMBIGUITY_RULE`, 34 such names). Each ``cite`` states its Statutes
at Large place twice -- a ``statviewer.htm?volume=&page=`` query and prose --
and :data:`STATUTES_AT_LARGE_RULE` reads the query first with the prose as
fallback: on release point 119-102, 12,988 cite rows state both and all agree, 56
state only the prose, 43 state neither, and none disagree, so the rule adds a
witness without moving a value.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from spicy_docs.sources.uscode.core import DEFAULT_MAX_ENTRIES_PER_PAGE, DEFAULT_MAX_PAGE_BYTES, UsCodeSourceError
from spicy_docs.sources.uscode.popular_names import parse_popular_names as _sd_parse_popular_names

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from refspec.registry.act_resolution import PopularNameRecord
from refspec.registry.citation_grammar import normalize_popular_name
from refspec.registry.infrastructure.artifact_serialization import (
    file_sha256,
    scan_for_secrets,
    scan_text_for_secrets,
)
from refspec.storage import canonical_json

#: The document this reads. Recorded in the receipt; never fetched by a build,
#: which reads the pinned bytes below so a rebuild is offline and repeatable.
POPULAR_NAMES_URL = "https://uscode.house.gov/popularnames/popularnames.htm"

#: The pinned capture. ``research/evidence/usc-regeneration-2026-08-31/README.md``
#: carries the fetch instant, the digest, and the accounting for the 16 bytes by
#: which it differs from the capture the frozen artifact was sealed from.
PINNED_HTML = REPO_ROOT / "research" / "evidence" / "usc-regeneration-2026-08-31" / "popularnames.htm.gz"

ARTIFACT_SCHEMA_VERSION = "usc-popular-names-artifact-v1"

#: Bump when a parse changes shape, so a receipt cannot silently describe bytes
#: a different parser would read.
PARSER_VERSION = "uscode-olrc-popular-names-v1"

#: Where the Statutes at Large volume and page come from, in order.
STATUTES_AT_LARGE_RULE = "statviewer-query-then-stated-citation-v1"

#: An alias target is read out of a construction, never out of prose that
#: resembles one.
SEE_TARGET_RULE = "target-read-only-from-a-see-or-renamed-construction-v1"

#: ``usckey`` is read as an anchor only in the one shape that is one.
USC_ANCHOR_RULE = "usckey-read-only-as-title-colon-section-v1"

#: One name, several enacting acts: kept, counted, never collapsed.
NAME_AMBIGUITY_RULE = "a-name-stating-several-enacting-acts-is-kept-and-counted-v1"

#: Every way this build declines to read something. Codes are data: the artifact
#: records them per row and the receipt counts them.
QUARANTINE_REASONS = (
    #: An entry whose ``<p class='popular-name'>`` is absent or empty. There is
    #: no name to file the entry's facts under.
    "entry_without_a_name",
    #: An information paragraph stating no ``content-type``. The kind is what
    #: says how the paragraph is to be read, so a paragraph without one is not
    #: read at all.
    "information_without_a_content_type",
    #: A ``usckey`` that is not ``title:section``. The appendix titles carry
    #: "18A:1" and "28A:Rule", and 18A is not U.S. Code title 18. The record is
    #: still written, with no anchor; this row is where the refused value
    #: survives.
    "usc_anchor_unparsable",
    #: A normalized name whose ``cite`` paragraphs state more than one Table III
    #: key. Every row is written; this is the count and the evidence.
    "name_states_several_enacting_acts",
)

#: The columns of the sealed table, in the order the frozen artifact states
#: them. ``name_key`` and ``see_also_key`` are the only derived columns; both
#: are :func:`refspec.registry.citation_grammar.normalize_popular_name` applied
#: to the column beside them.
POPULAR_NAME_COLUMNS = (
    "name",
    "name_key",
    "content_type",
    "table3_key",
    "usc_title",
    "usc_section",
    "see_also",
    "see_also_key",
    "release_point",
    "division",
    "statutes_at_large_volume",
    "statutes_at_large_page",
)
QUARANTINE_COLUMNS = ("source", "reason", "name", "raw_value")

#: "See Federal Water Pollution Control Act", "Renamed Internal Revenue Code of
#: 1939". Anchored at the start: the construction is how the tool spells a
#: redirect, and text that merely mentions an act is not one.
SEE_TARGET = re.compile(r"^\s*(?:see|renamed(?:\s+as)?)\s+(?P<target>.+?)\s*$", re.IGNORECASE)

_DEFECT_REASON_MAP = {"usc_key_unparsable": "usc_anchor_unparsable"}


@dataclass(frozen=True)
class EntryDefect:
    """An entry or paragraph this reader declined to read."""

    reason: str
    name: str
    raw_value: str | None = None

    def __post_init__(self) -> None:
        if self.reason not in QUARANTINE_REASONS:
            raise ValueError(f"undeclared quarantine reason: {self.reason!r}")


@dataclass(frozen=True)
class PopularNameScan:
    """What the page said, including what it said nothing readable about."""

    records: tuple[PopularNameRecord, ...] = ()
    defects: tuple[EntryDefect, ...] = ()
    entries: int = 0
    #: Attribute name -> how many times the page stated it without a column.
    stated_but_not_carried: dict[str, int] | None = None


def parse_popular_names(document: str) -> PopularNameScan:
    """Read the Popular Name Tool page via :mod:`spicy_docs.sources.uscode.popular_names`.

    Raw HTML parsing (entries, information paragraphs, ``statviewer.htm``/prose
    Statutes at Large witnesses, divisions, and ``usckey`` anchors) delegates to
    ``spicy-docs``; RefSpec applies its ``see_also`` redirect policy
    (:data:`SEE_TARGET`), quarantine reason spelling, and sealed-schema
    uncarried-attribute accounting (including ``datekey``).
    """

    raw = document.encode("utf-8")
    payload = b"<html><body>" + raw + b"</body></html>" if b"<html" not in raw[:4096].lower() else raw
    try:
        parsed = _sd_parse_popular_names(
            payload,
            max_bytes=max(len(payload), DEFAULT_MAX_PAGE_BYTES),
            max_entries=DEFAULT_MAX_ENTRIES_PER_PAGE,
        )
    except UsCodeSourceError as error:
        if "states no entry" in str(error):
            return PopularNameScan(records=(), defects=(), entries=0, stated_but_not_carried={})
        raise

    records: list[PopularNameRecord] = []
    datekey_count = 0
    for rec in parsed.records:
        if rec.date_key is not None:
            datekey_count += 1
        alias = SEE_TARGET.match(rec.stated) if rec.content_type in {"see", "renamed"} else None
        refused = rec.usc_key if (rec.usc_key and rec.usc_title is None) else None
        records.append(
            PopularNameRecord(
                name=rec.name,
                content_type=rec.content_type,
                table3_key=rec.table3_key,
                usc_title=rec.usc_title,
                usc_section=rec.usc_section,
                see_also=alias.group("target") if alias else None,
                release_point=rec.release_point,
                division=rec.division,
                statutes_at_large_volume=rec.statutes_at_large_volume,
                statutes_at_large_page=rec.statutes_at_large_page,
                statutes_at_large_witness=rec.statutes_at_large_witness,
                refused_usc_anchor=refused,
            )
        )
    defects = tuple(
        EntryDefect(
            reason=_DEFECT_REASON_MAP.get(defect.reason, defect.reason),
            name=defect.name,
            raw_value=defect.raw_value,
        )
        for defect in parsed.defects
    )
    uncarried = dict(parsed.stated_but_not_carried)
    if datekey_count:
        uncarried["datekey"] = uncarried.get("datekey", 0) + datekey_count
    return PopularNameScan(
        records=tuple(records),
        defects=defects,
        entries=parsed.entries,
        stated_but_not_carried=dict(sorted(uncarried.items())),
    )


def ambiguous_names(records: tuple[PopularNameRecord, ...]) -> dict[str, tuple[str, ...]]:
    """Normalized names whose ``cite`` paragraphs state several enacting acts.

    Implements :data:`NAME_AMBIGUITY_RULE`. The map is the receipt's evidence
    and the quarantine's content; no row is removed on account of it.
    """

    keys: dict[str, set[str]] = defaultdict(set)
    for record in records:
        if record.content_type == "cite" and record.table3_key:
            keys[normalize_popular_name(record.name)].add(record.table3_key)
    return {name: tuple(sorted(found)) for name, found in sorted(keys.items()) if len(found) > 1}


def table_rows(records: tuple[PopularNameRecord, ...]) -> list[dict[str, Any]]:
    """The sealed table's rows, in the frozen artifact's own column set."""

    return [
        {
            "name": record.name,
            "name_key": normalize_popular_name(record.name),
            "content_type": record.content_type,
            "table3_key": record.table3_key,
            "usc_title": record.usc_title,
            "usc_section": record.usc_section,
            "see_also": record.see_also,
            "see_also_key": normalize_popular_name(record.see_also) if record.see_also else None,
            "release_point": record.release_point,
            "division": record.division,
            "statutes_at_large_volume": record.statutes_at_large_volume,
            "statutes_at_large_page": record.statutes_at_large_page,
        }
        for record in records
    ]


def read_pinned_html(path: Path = PINNED_HTML) -> str:
    """The captured page, decompressed. ``.gz`` because 11 MB of it is chrome."""
    payload = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return payload.decode("utf-8")


def canonical_key(row: dict[str, Any], columns: tuple[str, ...] = POPULAR_NAME_COLUMNS) -> tuple[str, ...]:
    """A row as the sort key the sealed writer orders by."""
    return tuple("" if row.get(column) is None else str(row[column]) for column in columns)


def write_parquet(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    """Write VARCHAR columns in a fixed order, sorted, so bytes are stable."""

    # Every row table this builder seals passes through here, so the seal
    # invariant lives at the choke point rather than at each call site --
    # a later table added without a scan is then impossible rather than
    # merely unlikely.
    scan_for_secrets(rows, path.stem)
    ordered = sorted(rows, key=lambda row: canonical_key(row, columns))
    table = pa.table(
        {c: pa.array([None if r.get(c) is None else str(r[c]) for r in ordered], pa.string()) for c in columns}
    )
    pq.write_table(table, path, compression="zstd", sorting_columns=None)


def compare_to_frozen(rows: list[dict[str, Any]], frozen_table: Path) -> dict[str, Any]:
    """Account for every difference between derived and frozen rows.

    Two verdicts are reported separately, because they answer different
    questions. ``rows_identical`` compares all twelve columns. ``parsed_rows_
    identical`` compares the ten columns this parser reads out of the page,
    leaving out ``name_key`` and ``see_also_key`` -- the two columns that are
    not read but *derived*, by a normalizer that has changed since the frozen
    artifact was sealed. Where the derived columns differ,
    ``normalized_agreement`` states whether the loader recovers the derived
    key from the frozen row's original name or cross-reference. The stored
    keys have already lost punctuation that cannot be recovered from them.
    """

    frozen = pq.read_table(frozen_table).to_pylist()
    parsed = tuple(c for c in POPULAR_NAME_COLUMNS if c not in {"name_key", "see_also_key"})
    parsed_key = lambda row: canonical_key(row, parsed)  # noqa: E731

    derived_parsed = Counter(parsed_key(row) for row in rows)
    frozen_parsed = Counter(parsed_key(row) for row in frozen)
    report: dict[str, Any] = {
        "frozen_table": str(frozen_table),
        "derived_rows": len(rows),
        "frozen_rows": len(frozen),
        "rows_identical": sorted(canonical_key(r) for r in rows) == sorted(canonical_key(r) for r in frozen),
        "parsed_rows_identical": derived_parsed == frozen_parsed,
    }
    if derived_parsed != frozen_parsed:
        # The parse itself moved. Nothing below is meaningful, and forcing a
        # pairing would hide which rows appeared and which vanished.
        report["parsed_rows_only_in_derived"] = sorted((derived_parsed - frozen_parsed).elements())
        report["parsed_rows_only_in_frozen"] = sorted((frozen_parsed - derived_parsed).elements())
        return report

    differing = []
    changed_rows = 0
    for d, f in zip(sorted(rows, key=parsed_key), sorted(frozen, key=parsed_key), strict=True):
        before = len(differing)
        for field in ("name", "see_also"):
            column = f"{field}_key"
            if (d[column] or "") != (f[column] or ""):
                differing.append({
                    "name": f["name"],
                    "content_type": f["content_type"],
                    "column": column,
                    "frozen": f[column],
                    "derived": d[column],
                    "normalized_agreement": normalize_popular_name(f[field]) == d[column],
                })
        changed_rows += len(differing) != before
    report["rows_differing_only_in_a_derived_key"] = changed_rows
    report["all_differences_collapse_under_the_loader_normalizer"] = all(
        item["normalized_agreement"] for item in differing
    )
    report["differences"] = differing
    return report


def build(output_dir: Path, *, html_path: Path) -> dict:
    """Seal the popular-name table from one captured page."""

    output_dir.mkdir(parents=True, exist_ok=True)
    document = read_pinned_html(html_path)
    scan = parse_popular_names(document)
    rows = table_rows(scan.records)
    ambiguous = ambiguous_names(scan.records)

    quarantine = [
        {"source": "popular_names", "reason": defect.reason, "name": defect.name or None, "raw_value": defect.raw_value}
        for defect in scan.defects
    ] + [
        {
            "source": "popular_names",
            "reason": "name_states_several_enacting_acts",
            "name": name,
            "raw_value": " ".join(keys),
        }
        for name, keys in ambiguous.items()
    ]

    names_path = output_dir / "usc-popular-names.parquet"
    quarantine_path = output_dir / "quarantine.parquet"
    write_parquet(names_path, POPULAR_NAME_COLUMNS, rows)
    write_parquet(quarantine_path, QUARANTINE_COLUMNS, quarantine)

    witnesses = Counter(r.statutes_at_large_witness for r in scan.records if r.content_type == "cite")
    receipt = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "parser_version": PARSER_VERSION,
        "coverage": {
            "entries": scan.entries,
            "popular_name_rows": len(rows),
            "distinct_names": len({row["name_key"] for row in rows}),
            "content_types": dict(sorted(Counter(row["content_type"] for row in rows).items())),
            "release_points": sorted({row["release_point"] for row in rows if row["release_point"]}),
            "ambiguous_names": len(ambiguous),
            "quarantine_rows": len(quarantine),
            "quarantine_reasons": dict(sorted(Counter(row["reason"] for row in quarantine).items())),
        },
        "measured": {
            # The cross-check that makes STATUTES_AT_LARGE_RULE checkable rather
            # than merely stated. A non-zero disagreement count is a fact about
            # the page and must fail a build's reader, not change a value.
            "cite_rows_stating_both_places_and_agreeing": witnesses.get("both", 0),
            "cite_rows_stating_only_the_statviewer_query": witnesses.get("statviewer", 0),
            "cite_rows_stating_only_the_prose_citation": witnesses.get("stated", 0),
            "cite_rows_stating_neither": witnesses.get(None, 0),
            "cite_rows_where_the_two_places_disagree": witnesses.get("disagreement", 0),
            "stated_but_not_carried": scan.stated_but_not_carried,
            "ambiguous_names_sample": dict(list(ambiguous.items())[:5]),
        },
        "inputs": {
            "popular_names_url": POPULAR_NAMES_URL,
            "popular_names_capture": str(html_path.resolve().relative_to(REPO_ROOT))
            if html_path.resolve().is_relative_to(REPO_ROOT)
            else html_path.name,
            "popular_names_digest": f"sha256:{hashlib.sha256(document.encode('utf-8')).hexdigest()}",
            "popular_names_bytes": len(document.encode("utf-8")),
        },
        "rules": {
            "statutes_at_large_rule": STATUTES_AT_LARGE_RULE,
            "statutes_at_large_rule_derivation": (
                "Each cite paragraph states its Statutes at Large place twice: as a "
                "statviewer.htm?volume=&page= query and as prose. The query is read first because it "
                "is the machine-stated fact and carries a volume that link text elsewhere on OLRC "
                "omits; the prose is the fallback. Measured on release point 119-102: 12,988 cite "
                "rows state both and every one agrees, 56 state only the prose, 0 state only the "
                "query, 43 state neither, and none disagree. On this page the query is therefore a "
                "second witness rather than extra reach -- the rule adds a check without moving a "
                "value. The source columns match the frozen table."
            ),
            "see_target_rule": SEE_TARGET_RULE,
            "see_target_rule_derivation": (
                "An alias target is read only out of a see/renamed construction at the start of the "
                "paragraph, and only from a see or renamed paragraph. 'Also known as the 21st Century "
                "IDEA' reads exactly like a redirect and is not one: its content-type is "
                "also-known-as, so no target is minted from it."
            ),
            "usc_anchor_rule": USC_ANCHOR_RULE,
            "usc_anchor_rule_derivation": (
                "usckey is read as an anchor only in the shape title:section. Six paragraphs on "
                "release point 119-102 state an appendix key instead ('18A:1', '18A:16', '18A:61', "
                "'18A:Rule', '28A:Rule' twice); 18A is not U.S. Code title 18 and reading it as one "
                "would mint a section that does not exist. The record is written with no anchor and "
                "the refused value is kept in quarantine.parquet."
            ),
            "name_ambiguity_rule": NAME_AMBIGUITY_RULE,
            "name_ambiguity_rule_derivation": (
                "34 normalized names state more than one enacting act -- the Detainee Treatment Act "
                "of 2005 is both Pub. L. 109-148 and Pub. L. 109-163. Every row is written and the "
                "name is counted here. Choosing one act would invent a citation OLRC never made, and "
                "dropping the name would lose an act the tool lists."
            ),
            "quarantine_reasons": list(QUARANTINE_REASONS),
        },
        "outputs": {
            # Resolve ONCE and key from the resolved path: guarding on
            # path.resolve() while calling relative_to on the unresolved path
            # raised ValueError for the relative --output the usage block
            # itself shows, after both tables were written and before the
            # receipt existed (xhigh review catch, 2026-08-31).
            str(resolved.relative_to(REPO_ROOT)) if resolved.is_relative_to(REPO_ROOT) else resolved.name: {
                "digest": file_sha256(resolved),
                "rows": pq.ParquetFile(resolved).metadata.num_rows,
            }
            for resolved in (names_path.resolve(), quarantine_path.resolve())
        },
    }
    # The seal invariant this builder was ported without on 2026-08-31: a
    # receipt is scanned AFTER canonicalization, because a value assembled
    # from parts is only visible as a secret once it is one string.
    receipt_text = canonical_json(receipt)
    scan_text_for_secrets(receipt_text, f"{output_dir.name}/receipt.json")
    (output_dir / "receipt.json").write_text(receipt_text, encoding="utf-8")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--output", type=Path, help="directory to seal the derived table into")
    parser.add_argument("--html", type=Path, default=PINNED_HTML, help="the captured popularnames.htm (.gz accepted)")
    parser.add_argument(
        "--verify",
        type=Path,
        help="a sealed artifact directory to compare the derived table against, row by row",
    )
    args = parser.parse_args(argv)
    if args.output is None and args.verify is None:
        parser.error("one of --output or --verify is required")

    if args.output is not None:
        receipt = build(args.output, html_path=args.html)
        print(canonical_json(receipt["coverage"]))
    if args.verify is not None:
        rows = table_rows(parse_popular_names(read_pinned_html(args.html)).records)
        report = compare_to_frozen(rows, args.verify / "usc-popular-names.parquet")
        print(canonical_json(report))
        return 0 if report["parsed_rows_identical"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
