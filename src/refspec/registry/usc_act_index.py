"""Seal the U.S. Code act index from OLRC's Table III **bulk** release.

This build reads the whole of Table III from the pinned local zip
(:data:`BULK_SOURCE` -> :data:`BULK_MEMBER`) and writes the same artifact
schema as the per-page ancestor, with no network at all; the popular-name table
is carried over byte-identically from the artifact named by
``--popular-names-from`` and its digest restated in the receipt.

The member is not a well-formed XML document -- bare sibling ``<act>`` elements
with no wrapping root, so :data:`BULK_WELL_FORMEDNESS_DEFECT` -- and
:func:`iter_act_fragments` splits on ``</act>`` and refuses non-whitespace
bytes between fragments. Labels come from what OLRC states:
:data:`TABLE3_KEY_RULE` takes the ``search-key`` attribute with a pre-1957
act's full date narrowed to its year, and :data:`PAGE_SPAN_RULE` keeps a stated
page span's first page in the column -- read as an integer by
:class:`~refspec.registry.act_resolution.ActIndex` -- while writing the
verbatim span to ``quarantine.parquet``, counted in the receipt. Nothing the
file states is discarded in silence: a record without an ``<act-section>`` is
quarantined with its reason, and every seen-but-uncarried field is named with
its count.

Usage::

    python -m refspec.registry.usc_act_index --output output/usc-act-index-2026-08-22
    python -m refspec.registry.usc_act_index --output output/usc-act-index-2026-08-22 --verify
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from spicy_docs.sources.uscode.core import UsCodeSourceError
from spicy_docs.sources.uscode.table3 import (
    iter_act_fragments as _sd_iter_act_fragments,
)
from spicy_docs.sources.uscode.table3 import (
    parse_act_fragment as _sd_parse_act_fragment,
)

from refspec.parquet_layout import write_parquet_table
from refspec.registry.act_resolution import (
    GENERIC_ACT_STEM_STOPLIST as GENERIC_ACT_STEM_STOPLIST,
)
from refspec.registry.act_resolution import (
    UNRESOLVED_REASONS,
)
from refspec.registry.act_resolution import (
    ActIndex as ActIndex,
)
from refspec.registry.act_resolution import (
    StatutoryShortTitleMatch as StatutoryShortTitleMatch,
)
from refspec.registry.act_resolution import (
    find_statutory_short_titles as find_statutory_short_titles,
)
from refspec.registry.infrastructure.artifact_serialization import (
    file_sha256,
    producer_module_source,
    scan_for_secrets,
    scan_text_for_secrets,
)
from refspec.storage import canonical_json
from refspec.usc_hygiene import deduplicate_act_section_rows, normalize_usc_title, row_sort_key


def scan_text(
    text: str,
    index: ActIndex,
    *,
    deduplicate: bool = True,
) -> tuple[StatutoryShortTitleMatch, ...]:
    """Scan unstructured prose for enacted statutory short titles using ``index``."""

    return find_statutory_short_titles(text, index, deduplicate=deduplicate)

_REPO_ROOT = Path(__file__).resolve().parents[3]

#: The artifact shape, unchanged: this build writes the same three tables and
#: the same columns the 2026-08-02 artifact writes, because the consumer reads
#: them and a new shape would be a new consumer.
ARTIFACT_SCHEMA_VERSION = "usc-act-index-artifact-v2"

#: The parser these bytes were read by. The per-page ancestor is
#: ``uscode-olrc-parser-v2``; this one reads a different document in a
#: different format, so it says so rather than inheriting a version that would
#: make a receipt describe bytes a different parser read.
PARSER_VERSION = "uscode-olrc-table3-bulk-xml-v1"

#: OLRC's whole-of-Table-III release, acquired 2026-08-06, pinned by digest and
#: by byte length. Both halves are checked: a truncated download has the right
#: name and the wrong length, and a different release has the right length only
#: by coincidence.
BULK_SOURCE = "output/registry-real-data-sources/olrc-table3-xml-bulk-119-73.zip"
BULK_SOURCE_DIGEST = "sha256:93e1f233e081e47fc3680c4b699151c6d66329988fe21add3b6e9e62746aeea7"
BULK_SOURCE_BYTES = 14966992
BULK_MEMBER = "fulldump@119-73.xml"
BULK_MEMBER_BYTES = 126260704

#: The release point the bulk file states in its own name, and it is EARLIER
#: than the 119-102 the per-page artifact fetched. Every content difference
#: between the two Table III tables traces to that gap, and the receipt's
#: ``reproduction`` block counts them rather than asserting they are absent.
BULK_RELEASE_POINT = "119-73"

#: Why ``ElementTree.parse`` cannot read :data:`BULK_MEMBER`, stated as the
#: parser states it. The file opens with a blank line and 48,973 sibling
#: ``<act>`` elements at top level; line 29 is where the first ``</act>`` is
#: followed, on the same line, by the second ``<act`` at column 6. ``iterparse``
#: fails identically -- the defect is the document's shape, not the API.
BULK_WELL_FORMEDNESS_DEFECT = "junk after document element: line 29, column 6"

#: The key spelling ``usc-popular-names.parquet`` joins on, taken from OLRC's
#: own ``search-key`` rather than rebuilt from ``<num>``.
TABLE3_KEY_RULE = "olrc-search-key-with-a-pre-1957-date-narrowed-to-its-year-v1"

#: A stated page span keeps its first page in the column and its whole text in
#: quarantine, because the column is read as one integer.
PAGE_SPAN_RULE = "statutes-at-large-page-span-narrowed-to-its-first-page-v1"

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
ACT_SECTION_COLUMNS = (
    "table3_key",
    "act_section",
    "usc_title",
    "usc_section",
    "status",
    "statutes_at_large_volume",
    "statutes_at_large_page",
)
QUARANTINE_COLUMNS = ("source", "reason", "table3_key", "raw_value")

#: The two shapes a Table III key comes in, restated from the URL grammar the
#: per-page builder fetched by. A key outside it is not refused -- OLRC really
#: states 210 of them, all Public Resolutions -- but it is counted, because a
#: key the Popular Name Tool cannot spell is a row no citation can reach.
_TABLE3_KEY_SHAPE = re.compile(r"^(?:[1-9]\d{0,2}-[1-9]\d*|(?:1[789]|20)\d{2}:[1-9]\d*)$")

#: The leading integer of a stated Statutes at Large page, which is the page the
#: classification begins on whether the text names one page or a span.
_FIRST_PAGE = re.compile(r"^\s*(\d+)")

#: A build must not seal a secret. The scan is over what is written, not what
#: was read, so a credential in an environment variable cannot reach the file.

#: Everything the reader sees on an ``<act>`` or a ``<record>`` that the sealed
#: columns have nowhere to put. Named here, counted in the receipt: "the schema
#: cannot carry this" is a fact a consumer is owed, and a silent drop is not.
_NOT_CARRIED_ACT = (
    "id",
    "congress",
    "date",
    "sequence",
    "insertion",
    "format",
    "print-in-supplement",
    "include-in-online-release-point",
)
_NOT_CARRIED_RECORD = ("id", "sequence", "usckey", "print-in-supplement")


class BulkFormatError(ValueError):
    """The bulk member is not shaped the way this reader proved it was."""


@dataclass(frozen=True)
class BulkRecord:
    """One ``<record>``: what OLRC states about one classification."""

    act_section: str | None
    statutes_at_large_page: str | None
    usc_title: str | None
    usc_section: str | None
    status: str | None


@dataclass(frozen=True)
class BulkAct:
    """One ``<act>`` element, with the key it is filed under."""

    table3_key: str
    search_key: str
    congress: str
    date: str
    num: str
    statutes_at_large_volume: str
    records: tuple[BulkRecord, ...]


def table3_key_from_search_key(search_key: str) -> str:
    """OLRC's ``search-key``, in the spelling the popular-name table joins on.

    A modern act's search key is already the Table III key (``103-414``). A
    pre-1957 act's carries the full enactment date (``1948-06-30:758``) where
    the Popular Name Tool carries only the year (``1948:758``), so the date is
    narrowed and nothing else is touched.

    Reading the *stated* key is the whole point. ``<num>`` alone is ambiguous:
    ``78-80`` is both a plausible public law number and the 1956 session-law
    chapter this file actually contains, and only ``search-key`` says which.
    """

    head, separator, tail = search_key.partition(":")
    if not separator:
        return search_key
    if not re.fullmatch(r"(?:1[789]|20)\d{2}-\d{2}-\d{2}", head):
        raise BulkFormatError(f"a pre-1957 search key that is not date-prefixed: {search_key!r}")
    return f"{head[:4]}:{tail}"


def iter_act_fragments(stream: BinaryIO, *, block_size: int = 1 << 22) -> Iterator[bytes]:
    """Every ``<act>`` element of the bulk member, one at a time.

    Delegates raw fragment splitting and junk refusal to
    :func:`spicy_docs.sources.uscode.table3.iter_act_fragments`, reading
    ``stream`` in ``block_size`` chunks so block boundaries never affect the
    result.
    """

    member = b"".join(iter(lambda: stream.read(block_size), b""))
    try:
        yield from _sd_iter_act_fragments(member)
    except UsCodeSourceError as error:
        raise BulkFormatError(str(error)) from error


def parse_act(fragment: bytes | str) -> BulkAct:
    """One ``<act>`` fragment, as the file states it, with RefSpec's ``table3_key`` rule."""

    raw = fragment.encode("utf-8") if isinstance(fragment, str) else fragment
    text = fragment.decode("utf-8") if isinstance(fragment, bytes) else fragment
    try:
        parsed = _sd_parse_act_fragment(raw, max_bytes=max(len(raw), 4 * 1024 * 1024))
    except UsCodeSourceError as error:
        raise BulkFormatError(f"{error}: {text[:60]!r}") from error

    return BulkAct(
        table3_key=table3_key_from_search_key(parsed.search_key),
        search_key=parsed.search_key,
        congress=parsed.congress,
        date=parsed.date,
        num=parsed.num,
        statutes_at_large_volume=parsed.statutes_at_large_volume,
        records=tuple(
            BulkRecord(
                act_section=record.act_section,
                statutes_at_large_page=record.statutes_at_large_page,
                usc_title=record.usc_title,
                usc_section=record.usc_section,
                status=record.usc_status,
            )
            for record in parsed.records
        ),
    )


def _is_stated_span(page: str) -> bool:
    """True when a stated Statutes at Large page names a span, not one page.

    The same rule :data:`PAGE_SPAN_RULE` narrows by: the text's leading
    integer (:data:`_FIRST_PAGE`) differs from the whole trimmed string --
    "3440, 3441" narrows to "3440" and is a span; "23" matches itself and is
    not. A page with no leading integer at all is not a span; that is counted
    separately as ``pages_unreadable``. Read the same way whether or not the
    record keeps its own row in ``usc-act-sections.parquet``, so the acts
    stating a span are one countable population instead of two.
    """

    first = _FIRST_PAGE.match(page)
    return first is not None and first.group(1) != page.strip()


def iter_bulk_acts(zip_path: Path, *, member: str = BULK_MEMBER) -> Iterator[BulkAct]:
    """Every act of the bulk release, streamed out of the zip."""

    with zipfile.ZipFile(zip_path) as archive, archive.open(member) as handle:
        for fragment in iter_act_fragments(handle):
            yield parse_act(fragment)


def _write_parquet(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    """Write VARCHAR columns in a fixed order, sorted, with ZSTD, page indexes, and bounded dicts."""

    import pyarrow as pa

    ordered = sorted(rows, key=lambda row: row_sort_key(row, columns))
    table = pa.table(
        {c: pa.array([None if r.get(c) is None else str(r[c]) for r in ordered], pa.string()) for c in columns}
    )
    write_parquet_table(table, path)


def verify_source(zip_path: Path) -> list[str]:
    """Check the bulk zip and its one member against the pins above."""

    problems: list[str] = []
    if not zip_path.is_file():
        return [f"no bulk source at {zip_path}"]
    if zip_path.stat().st_size != BULK_SOURCE_BYTES:
        problems.append(f"bulk source is {zip_path.stat().st_size} bytes, pinned at {BULK_SOURCE_BYTES}")
    observed = file_sha256(zip_path)
    if observed != BULK_SOURCE_DIGEST:
        problems.append(f"bulk source drifted: expected {BULK_SOURCE_DIGEST}, observed {observed}")
    with zipfile.ZipFile(zip_path) as archive:
        members = {info.filename: info.file_size for info in archive.infolist()}
    if BULK_MEMBER not in members:
        problems.append(f"bulk source has no member {BULK_MEMBER}: {sorted(members)}")
    elif members[BULK_MEMBER] != BULK_MEMBER_BYTES:
        problems.append(f"{BULK_MEMBER} is {members[BULK_MEMBER]} bytes, pinned at {BULK_MEMBER_BYTES}")
    return problems


def _repo_relative(path: Path) -> str:
    """A repo-relative path when possible, else the basename.

    Absolute scratch paths in a receipt make two rebuilds from two working
    directories differ for a reason that is not about the data.
    """

    resolved = path.resolve()
    try:
        return str(resolved.relative_to(_REPO_ROOT))
    except ValueError:
        return resolved.name


def _read_rows(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    return pq.read_table(path).to_pylist()


def _compare_with(reference_dir: Path, section_rows: list[dict[str, Any]]) -> dict[str, object]:
    """How much of a reference artifact's Table III table this one reproduces.

    Restricted to the keys the reference actually holds -- it fetched 24 laws
    and this build reads 23,147, so a comparison over everything would say only
    that this one is larger. Rows are compared as a MULTISET of all seven
    columns, so a row that moved between keys is not counted as unchanged.
    """

    reference = _read_rows(reference_dir / "usc-act-sections.parquet")
    shared = {row["table3_key"] for row in reference}
    mine = [row for row in section_rows if row["table3_key"] in shared]

    def multiset(rows: list[dict[str, Any]]) -> Counter:
        return Counter(tuple(row.get(column) for column in ACT_SECTION_COLUMNS) for row in rows)

    theirs, ours = multiset(reference), multiset(mine)
    return {
        "reference": _repo_relative(reference_dir),
        "reference_rows": len(reference),
        "reference_table3_keys": len(shared),
        "table3_keys_present_here": len(shared & {row["table3_key"] for row in mine}),
        "rows_here_for_those_keys": len(mine),
        "rows_reproduced_identically": sum((theirs & ours).values()),
        "rows_only_in_reference": sum((theirs - ours).values()),
        "rows_only_here": sum((ours - theirs).values()),
    }


def build(
    output_dir: Path,
    *,
    zip_path: Path,
    popular_names_from: Path,
    compare_with: Path | None,
) -> dict:
    """Read the bulk file once and seal the artifact from it."""

    problems = verify_source(zip_path)
    if problems:
        raise SystemExit("refusing to build from an unpinned bulk source: " + "; ".join(problems))

    output_dir.mkdir(parents=True, exist_ok=True)
    quarantine: list[dict[str, Any]] = []
    section_rows: list[dict[str, Any]] = []

    acts = records = 0
    keys: Counter[str] = Counter()
    volumes_by_key: dict[str, set[str]] = {}
    congresses_by_key: dict[str, set[str]] = {}
    nonstandard_keys: Counter[str] = Counter()
    status_prefixes: Counter[str] = Counter()
    status_values: set[str] = set()
    not_carried: Counter[str] = Counter()
    narrowed = unreadable_page = without_act_section = page_spans_stated = 0
    appendix_titles_normalized = title_placeholders_quarantined = 0

    for act in iter_bulk_acts(zip_path):
        acts += 1
        keys[act.table3_key] += 1
        volumes_by_key.setdefault(act.table3_key, set()).add(act.statutes_at_large_volume)
        congresses_by_key.setdefault(act.table3_key, set()).add(act.congress)
        if not _TABLE3_KEY_SHAPE.fullmatch(act.table3_key):
            nonstandard_keys[act.table3_key] += 1
        for attribute in _NOT_CARRIED_ACT:
            not_carried[f"act/@{attribute}"] += 1
        for record in act.records:
            records += 1
            for attribute in _NOT_CARRIED_RECORD:
                not_carried[f"record/@{attribute}"] += 1
            if record.status:
                status_values.add(record.status)
                status_prefixes[record.status.split()[0]] += 1
            if not record.act_section:
                # No act section is no key: Table III answers "which section of
                # WHICH act", and this record names only the second half. Its
                # page is never narrowed -- there is no row to narrow it INTO
                # -- but a span stated here is still part of the 20,809, so it
                # is counted before the row is quarantined out of reach.
                without_act_section += 1
                if record.statutes_at_large_page is not None and _is_stated_span(record.statutes_at_large_page):
                    page_spans_stated += 1
                quarantine.append(
                    {
                        "source": "table3_bulk_xml",
                        "reason": "record_without_act_section",
                        "table3_key": act.table3_key,
                        "raw_value": canonical_json(
                            {
                                "statutes_at_large_page": record.statutes_at_large_page,
                                "usc_title": record.usc_title,
                                "usc_section": record.usc_section,
                                "status": record.status,
                            }
                        ),
                    }
                )
                continue
            normalized_title, title_issue = normalize_usc_title(record.usc_title)
            if title_issue == "usc_title_appendix_normalized":
                appendix_titles_normalized += 1
                quarantine.append(
                    {
                        "source": "table3_bulk_xml",
                        "reason": title_issue,
                        "table3_key": act.table3_key,
                        "raw_value": f"{record.act_section} -> {record.usc_title} -> {normalized_title}",
                    }
                )
            elif title_issue is not None:
                title_placeholders_quarantined += 1
                if record.statutes_at_large_page is not None and _is_stated_span(record.statutes_at_large_page):
                    page_spans_stated += 1
                quarantine.append(
                    {
                        "source": "table3_bulk_xml",
                        "reason": title_issue,
                        "table3_key": act.table3_key,
                        "raw_value": canonical_json(
                            {
                                "act_section": record.act_section,
                                "statutes_at_large_page": record.statutes_at_large_page,
                                "usc_title": record.usc_title,
                                "usc_section": record.usc_section,
                                "status": record.status,
                            }
                        ),
                    }
                )
                continue
            page = record.statutes_at_large_page
            if page is not None:
                first = _FIRST_PAGE.match(page)
                if first is None:
                    unreadable_page += 1
                    quarantine.append(
                        {
                            "source": "table3_bulk_xml",
                            "reason": "statutes_at_large_page_unreadable",
                            "table3_key": act.table3_key,
                            "raw_value": f"{record.act_section} -> {page}",
                        }
                    )
                    page = None
                elif _is_stated_span(page):
                    narrowed += 1
                    page_spans_stated += 1
                    quarantine.append(
                        {
                            "source": "table3_bulk_xml",
                            "reason": "statutes_at_large_page_span_narrowed",
                            "table3_key": act.table3_key,
                            "raw_value": f"{record.act_section} -> {page}",
                        }
                    )
                    page = first.group(1)
                else:
                    page = first.group(1)
            section_rows.append(
                {
                    "table3_key": act.table3_key,
                    "act_section": record.act_section,
                    "usc_title": normalized_title,
                    "usc_section": record.usc_section,
                    "status": record.status,
                    "statutes_at_large_volume": act.statutes_at_large_volume,
                    "statutes_at_large_page": page,
                }
            )

    section_rows, dropped_duplicates = deduplicate_act_section_rows(section_rows, ACT_SECTION_COLUMNS)
    for dup in dropped_duplicates:
        quarantine.append(
            {
                "source": "table3_bulk_xml",
                "reason": "exact_duplicate_row",
                "table3_key": dup["table3_key"],
                "raw_value": canonical_json(dup),
            }
        )

    name_rows = _read_rows(popular_names_from / "usc-popular-names.parquet")
    # Every table3_key any "cite" row states, as a SET -- order-free by
    # construction, and deliberately not a per-name resolution. 34 of the
    # table's name_keys name multiple table3_keys ('detainee treatment act
    # of 2005' -> {109-148, 109-163}), which is real source ambiguity.
    # ActIndex.from_artifact now retains those alternatives. A private
    # setdefault restating that choice here previously made this count move
    # with parquet row order (8,391 by file order, 8,392 by a sorted
    # tie-break) while also reading the STORED name_key rather than the
    # normalized one ActIndex now keys by.
    index_keys = {row["table3_key"] for row in name_rows if row["content_type"] == "cite" and row["table3_key"]}

    scan_for_secrets(section_rows, "usc-act-sections")
    scan_for_secrets(quarantine, "quarantine")

    names_path = output_dir / "usc-popular-names.parquet"
    sections_path = output_dir / "usc-act-sections.parquet"
    quarantine_path = output_dir / "quarantine.parquet"
    shutil.copyfile(popular_names_from / "usc-popular-names.parquet", names_path)
    _write_parquet(sections_path, ACT_SECTION_COLUMNS, section_rows)
    _write_parquet(quarantine_path, QUARANTINE_COLUMNS, quarantine)

    carried_receipt = json.loads((popular_names_from / "receipt.json").read_text(encoding="utf-8"))
    reached = {row["table3_key"] for row in section_rows}
    receipt = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "parser_version": PARSER_VERSION,
        "coverage": {
            "acts_requested": len(keys),
            "acts_reached": len(reached),
            "acts_incomplete": 0,
            "popular_name_rows": len(name_rows),
            "distinct_names": len({row["name_key"] for row in name_rows}),
            "act_section_rows": len(section_rows),
            "act_section_rows_with_stat_page": sum(1 for row in section_rows if row["statutes_at_large_page"]),
            "acts_with_division": sum(1 for row in name_rows if row["division"]),
            "quarantine_rows": len(quarantine),
            "quarantine_reasons": dict(sorted(Counter(row["reason"] for row in quarantine).items())),
        },
        # Nothing failed to be read: the source is one local file that either
        # parses whole or fails the build. The key is kept so a consumer's
        # `incomplete_sources` has the same shape it has for the 08-02 artifact
        # -- and its emptiness is the finding that Pub. L. 119-21, the one page
        # the per-page build could not fetch, is in this file.
        "source_incomplete": [],
        "inputs": {
            "bulk_source": BULK_SOURCE,
            "bulk_source_digest": BULK_SOURCE_DIGEST,
            "bulk_source_bytes": BULK_SOURCE_BYTES,
            "bulk_member": BULK_MEMBER,
            "bulk_member_bytes": BULK_MEMBER_BYTES,
            "bulk_release_point": BULK_RELEASE_POINT,
            "bulk_source_acquired": BULK_SOURCE_ACQUIRED,
            "bulk_source_availability": BULK_SOURCE_AVAILABILITY,
            "bulk_source_retained_at": BULK_SOURCE_RETAINED_AT,
            "popular_names_carried_from": _repo_relative(popular_names_from),
            "popular_names_digest": file_sha256(names_path),
            "popular_names_url": carried_receipt["inputs"]["popular_names_url"],
            "popular_names_source_digest": carried_receipt["inputs"]["popular_names_digest"],
            "popular_names_release_point": sorted(
                {row["release_point"] for row in name_rows if row["release_point"]}
            ),
        },
        "measured": {
            "bulk_act_elements": acts,
            "bulk_record_elements": records,
            "bulk_distinct_table3_keys": len(keys),
            "table3_keys_stated_by_more_than_one_act_element": sum(1 for count in keys.values() if count > 1),
            # A key whose every record states a U.S. Code target but no act
            # section classifies nothing Table III can be ASKED about, since a
            # lookup is (key, act section). Counted, because "reached 15,189 of
            # 23,147" is otherwise an unexplained subtraction.
            "table3_keys_classifying_no_keyable_record": len(keys) - len(reached),
            "records_without_act_section": without_act_section,
            # Every record stating a page SPAN, whether or not it has an
            # <act-section> to be narrowed into a kept row. The narrower field
            # below is the subset that does; the gap between the two is the
            # count already quarantined as `record_without_act_section`.
            "page_spans_stated": page_spans_stated,
            "page_spans_narrowed_to_first_page": narrowed,
            "pages_unreadable": unreadable_page,
            "appendix_titles_normalized": appendix_titles_normalized,
            "usc_title_placeholders_quarantined": title_placeholders_quarantined,
            "exact_duplicate_rows_dropped": len(dropped_duplicates),
            # OLRC states 210 Public Resolution keys the Table III URL grammar
            # cannot spell. They are CARRIED, not refused -- they are real
            # classifications -- and counted here because no popular name
            # reaches them.
            "table3_keys_outside_the_url_grammar": len(nonstandard_keys),
            "acts_outside_the_url_grammar": sum(nonstandard_keys.values()),
            "table3_keys_outside_the_url_grammar_sample": sorted(nonstandard_keys)[:5],
            # A year:chapter key is not unique across sessions: 49 keys are
            # stated by acts in two Statutes at Large volumes -- '1813:18' is
            # in volumes 2 and 3. The popular-name table uses the same
            # spelling, so this is the source's ambiguity, not this build's --
            # named so a consumer can see it.
            "table3_keys_spanning_two_statutes_at_large_volumes": sum(
                1 for volumes in volumes_by_key.values() if len(volumes) > 1
            ),
            # A SEPARATE 49, over a SEPARATE condition -- not the same 49 keys
            # under another name. The two sets differ by six each way: 1939:2,
            # 1954:736, 87-845, 93-107, 98-47 and 98-53 span two volumes but
            # one Congress; 1797:7, 1837:1, 1861:20, 1861:49, 1861:59 and
            # 1861:60 span two Congresses but one volume. The four
            # public-law-shaped keys in the first group are not a
            # year:chapter collision at all -- OLRC states two <act> elements
            # for that one law, and the elements disagree with each other
            # about which Statutes at Large volume it is in (87-845: '76' and
            # '76A'), so the sealed table carries both.
            "table3_keys_spanning_two_congresses": sum(
                1 for congresses in congresses_by_key.values() if len(congresses) > 1
            ),
            "status_values_distinct": len(status_values),
            "status_value_prefixes": dict(sorted(status_prefixes.items(), key=lambda item: (-item[1], item[0]))),
            "popular_name_cite_table3_keys": len(index_keys),
            "popular_name_cite_table3_keys_covered": len(index_keys & set(keys)),
            "popular_name_cite_table3_keys_absent": len(index_keys - set(keys)),
            # Read but uncarryable: the sealed columns have nowhere to put
            # these, and a consumer is owed the count rather than the silence.
            "stated_but_not_carried": dict(sorted(not_carried.items())),
        },
        #: The bytes of the two modules that decide what these tables contain:
        #: this builder, and the resolver whose vocabulary the rules block now
        #: states. Copied from the Unified Agenda's producer block (REF-067)
        #: because the same gap was open here and nobody could see it: on
        #: 2026-09-05 the sealed artifact turned out to have been written by
        #: code three commits stale, and `--verify` had passed throughout,
        #: because it compares the tables to the receipt and both were built
        #: together. Nothing compared the receipt to the code that would
        #: produce it today.
        "producers": {
            name: file_sha256(_producer_module_path(name)) for name in PRODUCER_MODULES
        },
        "rules": {
            **carried_receipt["rules"],
            # DERIVED, not carried. Everything else in this block is inherited
            # from the per-page receipt, and this field inherited itself into a
            # fossil: the resolver's vocabulary grew to nine codes while the
            # sealed receipt still stated the seven it had on 2026-08-02, and
            # nothing compared the two. A consumer told to read the taxonomy
            # from the artifact -- which is the right instruction -- was handed
            # a list missing `act_division_conflict` and `sources_disagree`.
            # Taking it from the resolver at build time makes the receipt true
            # by construction and makes any future code appear here without
            # anyone remembering to add it.
            "unresolved_reasons": list(UNRESOLVED_REASONS),
            "coverage_selection": "every-act-the-bulk-release-states-v1",
            "coverage_selection_derivation": (
                "the per-page ancestor asked for the acts one corpus cited, so `acts_requested` "
                "was 27; this build reads one local file and asks for nothing, so the same field "
                "counts every Table III key the release states (23,147) and `acts_reached` counts "
                "those with at least one record this schema can key"
            ),
            "table3_key_rule": TABLE3_KEY_RULE,
            "table3_key_rule_derivation": (
                "the Table III key is OLRC's own search-key attribute, with a pre-1957 act's full "
                "enactment date narrowed to its year because that is the spelling the Popular Name "
                "Tool joins on ('1948-06-30:758' -> '1948:758'). Re-deriving the key from <num> "
                "instead reads the 1956 session-law chapter 78-80 as Public Law 78-80, which "
                "search-key ('1956-03-02:78-80') states plainly that it is not"
            ),
            "page_span_rule": PAGE_SPAN_RULE,
            "page_span_rule_derivation": (
                "20,809 records state a page SPAN ('3440, 3441', '1007-1009'). 20,371 of them have "
                "an <act-section>, so the column is read as one integer by the consumer, the row "
                "keeps the span's first page -- the page the classification begins on -- and the "
                "verbatim span is written to quarantine.parquet under "
                "statutes_at_large_page_span_narrowed, counted here, and lost by nobody. The other "
                "438 have no <act-section> at all, so they were already quarantined as "
                "record_without_act_section -- span text and all -- before the page column is ever "
                "read"
            ),
            "well_formedness_defect": BULK_WELL_FORMEDNESS_DEFECT,
            "well_formedness_defect_derivation": (
                "the member is a bare concatenation of sibling <act> elements with no XML "
                "declaration and no wrapping root, so the SECOND <act> is junk after the document "
                "element; ElementTree.parse and ElementTree.iterparse both refuse the whole file, "
                "and the reader splits on </act> and checks that every byte between two fragments "
                "is whitespace"
            ),
        },
        "outputs": {
            _repo_relative(path): {"digest": file_sha256(path), "rows": len(rows)}
            for path, rows in ((names_path, name_rows), (sections_path, section_rows), (quarantine_path, quarantine))
        },
    }
    if compare_with is not None:
        receipt["reproduction"] = _compare_with(compare_with, section_rows)
    receipt_text = canonical_json(receipt)
    scan_text_for_secrets(receipt_text, "receipt.json")
    (output_dir / "receipt.json").write_text(receipt_text, encoding="utf-8")
    return receipt


#: The modules whose bytes decide these tables. `usc_act_index` parses and
#: writes them; `act_resolution` supplies the refusal vocabulary the receipt
#: states, so a code the resolver adds must reach the artifact.
#: What a consumer holding only the distributed tables needs to know about the
#: input they came from, because that input is not distributed with them.
#:
#: The acquisition date is what the record states, not what a filesystem says:
#: the 2026-08-05 pass recorded "fetched by plain curl" and no address, and
#: both retained copies carry an mtime of 2026-08-06 17:24. Consistent, and
#: neither is proof of a fetch time, so the field says which is which.
BULK_SOURCE_ACQUIRED = "2026-08-05 acquisition pass; both retained copies carry mtime 2026-08-06T17:24"

#: Probed 2026-08-22: /table3/, /download/releasepoints/us/pl/119/73/ and
#: /classification/ all answer OLRC's soft-404 for `fulldump@119-73` in either
#: extension, and neither download.shtml nor classification/tables.shtml links
#: a bulk Table III file. So this artifact cannot be rebuilt from the publisher
#: — only verified against retained bytes.
BULK_SOURCE_AVAILABILITY = "publisher no longer serves release point 119-73 at any probed path (2026-08-22)"

#: A LOCATION, not an identity. The digest above is the identity; this says
#: where a copy is kept, and it is deliberately outside this repository because
#: a 14,966,992-byte source-native input is not an atlas product. Two copies on
#: one volume plus a digest in a pushed repository is not durability, and the
#: backup destination for the store is a separate, open question.
BULK_SOURCE_RETAINED_AT = "corpora/supply-2026-09-02/blobs/sha256/<bulk_source_digest>"


PRODUCER_MODULES: tuple[str, ...] = (
    "usc_act_index",
    "act_resolution",
    "refspec.usc_hygiene",
    "refspec.parquet_layout",
    "spicy_docs.sources.uscode.table3",
    "spicy_docs.reading.xml",
)


def _producer_module_path(name: str) -> Path:
    """The source file a producer module must have here (or in the installed wheel), refused by name if absent.

    Absence means the checkout or installed dependency is missing code this
    build depends on, not that there was nothing to hash — writing NULL
    provenance would be indistinguishable from "nothing to record". The same
    argument as the Unified Agenda's `_producer_module_source`, and the same
    refusal.
    """

    if name.startswith(("spicy_docs.", "refspec.")):
        try:
            return producer_module_source(name)
        except ValueError as error:
            raise SystemExit(f"refusing to seal: {error}") from error
    path = Path(__file__).resolve().parent / f"{name}.py"
    if not path.is_file():
        raise SystemExit(f"refusing to seal: producer module {name} is not in this checkout ({path})")
    return path


def stale_producers(output_dir: Path) -> list[str]:
    """Producer modules whose bytes differ from those that wrote this artifact.

    A NOTE rather than a failure, exactly as the Unified Agenda treats it: the
    tables can be intact and still have been written by code the tree no longer
    holds, which is a rebuild to schedule, not a corruption to refuse. An
    artifact sealed before this block existed carries no `producers` key and is
    reported as such rather than silently passing — the 2026-09-05 case, where
    a three-commit-stale build verified clean for two weeks.
    """

    receipt_path = Path(output_dir) / "receipt.json"
    if not receipt_path.is_file():
        return []
    recorded = json.loads(receipt_path.read_text(encoding="utf-8")).get("producers")
    if recorded is None:
        return [f"{name} (the receipt predates the producer block)" for name in PRODUCER_MODULES]
    return sorted(
        name
        for name in PRODUCER_MODULES
        if recorded.get(name) != file_sha256(_producer_module_path(name))
    )


def verify_artifact(output_dir: Path, *, zip_path: Path | None = None) -> list[str]:
    """Check the artifact on disk against its own receipt; name every failure."""

    import pyarrow.parquet as pq

    output_dir = Path(output_dir)
    receipt_path = output_dir / "receipt.json"
    if not receipt_path.is_file():
        return [f"no receipt at {receipt_path}"]
    recorded = json.loads(receipt_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    if recorded.get("schema_version") != ARTIFACT_SCHEMA_VERSION:
        problems.append(f"receipt declares schema_version {recorded.get('schema_version')!r}")
    if recorded.get("parser_version") != PARSER_VERSION:
        problems.append(f"receipt declares parser_version {recorded.get('parser_version')!r}")
    for stated, expected in (
        ("bulk_source_digest", BULK_SOURCE_DIGEST),
        ("bulk_source_bytes", BULK_SOURCE_BYTES),
        ("bulk_member", BULK_MEMBER),
        ("bulk_member_bytes", BULK_MEMBER_BYTES),
    ):
        if recorded.get("inputs", {}).get(stated) != expected:
            problems.append(f"receipt states {stated}={recorded.get('inputs', {}).get(stated)!r}, pinned {expected!r}")
    expected_columns = {
        "usc-popular-names.parquet": POPULAR_NAME_COLUMNS,
        "usc-act-sections.parquet": ACT_SECTION_COLUMNS,
        "quarantine.parquet": QUARANTINE_COLUMNS,
    }
    for stated_path, meta in sorted(recorded.get("outputs", {}).items()):
        path = output_dir / Path(stated_path).name
        if not path.is_file():
            problems.append(f"missing table file: {path.name}")
            continue
        observed = file_sha256(path)
        if observed != meta["digest"]:
            # Named and then left alone. Bytes the receipt disowns are not this
            # artifact's, and reading them would raise where a verifier owes a
            # message: a truncated parquet is not even a parquet.
            problems.append(f"{path.name} drifted: expected {meta['digest']}, observed {observed}")
            continue
        schema = pq.read_schema(path)
        columns = expected_columns.get(path.name)
        if columns is not None and tuple(schema.names) != columns:
            problems.append(f"{path.name} columns are {tuple(schema.names)}, expected {columns}")
        if columns is not None and any(str(schema.field(name).type) != "string" for name in schema.names):
            problems.append(f"{path.name} has a non-string column: {schema}")
        rows = pq.ParquetFile(path).metadata.num_rows
        if rows != meta["rows"]:
            problems.append(f"{path.name} has {rows} rows, receipted at {meta['rows']}")
    coverage = recorded.get("coverage", {})
    sections = output_dir / "usc-act-sections.parquet"
    # Only over bytes the digest already vouched for; a file the loop above
    # named as drifted has nothing left to say about coverage.
    if (
        sections.is_file()
        and not any(sections.name in problem for problem in problems)
        and coverage.get("act_section_rows") != pq.ParquetFile(sections).metadata.num_rows
    ):
        problems.append("receipt coverage.act_section_rows disagrees with the sealed table")
    if zip_path is not None:
        problems.extend(verify_source(zip_path))
    return problems


def main(argv: list[str] | None = None) -> int:
    """Build (default) or verify the U.S. Code act index from OLRC's bulk Table III.

    ``python -m refspec.registry.usc_act_index`` reads
    ``olrc-table3-xml-bulk-119-73.zip`` once, carries the popular-name table
    over from the artifact ``--popular-names-from`` names, and writes the three
    tables and the receipt. ``--verify`` re-hashes what is on disk against that
    receipt and builds nothing. Neither path reaches the network.
    """

    import argparse

    parser = argparse.ArgumentParser(description=(main.__doc__ or "").splitlines()[0])
    parser.add_argument("--output", type=Path, default=_REPO_ROOT / "output/usc-act-index-2026-08-22")
    parser.add_argument("--bulk-source", type=Path, default=_REPO_ROOT / BULK_SOURCE)
    parser.add_argument(
        "--popular-names-from",
        type=Path,
        default=_REPO_ROOT / "output/usc-act-index-2026-08-02",
        help="sealed artifact whose usc-popular-names.parquet is carried over unchanged",
    )
    parser.add_argument(
        "--compare-with",
        type=Path,
        default=_REPO_ROOT / "output/usc-act-index-2026-08-02",
        help="sealed artifact whose Table III rows this build's reproduction is measured against",
    )
    parser.add_argument("--verify", action="store_true", help="verify the artifact against its receipt")
    parser.add_argument(
        "--scan-text",
        type=str,
        default=None,
        help="scan unstructured prose against the sealed act index and emit resolved statutory short titles as JSON",
    )
    args = parser.parse_args(argv)

    if args.scan_text is not None:
        index = ActIndex.from_artifact(args.output)
        hits = scan_text(args.scan_text, index)
        print(
            canonical_json(
                [
                    {
                        "act_key": hit.act_key,
                        "end": hit.end,
                        "start": hit.start,
                        "surface": hit.surface,
                        "table3_key": hit.table3_key,
                    }
                    for hit in hits
                ]
            )
        )
        return 0

    if args.verify:
        problems = verify_artifact(args.output, zip_path=args.bulk_source)
        for problem in problems:
            print(f"FAIL  {problem}")
        if not problems:
            print(f"PASS  artifact at {args.output} matches its receipt")
        stale = stale_producers(args.output)
        if stale:
            print(f"NOTE  the artifact was written by other code than these: {', '.join(stale)}")
        return 1 if problems else 0

    receipt = build(
        args.output,
        zip_path=args.bulk_source,
        popular_names_from=args.popular_names_from,
        compare_with=args.compare_with,
    )
    print(json.dumps(receipt["coverage"], indent=2, sort_keys=True))
    print(json.dumps(receipt["measured"], indent=2, sort_keys=True))
    if "reproduction" in receipt:
        print(json.dumps(receipt["reproduction"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
