"""Neutral disagreement taxonomy for RefSpec crosswalk discrepancy governance.

Neither side of a crosswalk comparison is presumed right: every discrepancy
starts ``unclassified`` (blocking) until an evidence-backed investigation
classifies it. ``unclassified``, ``local-encoding-wrong``, and ``mapping-wrong``
block serving/promotion (``blocks: true``); ``counterpart-differs-from-law``,
``source-differs``, and ``convention`` do not (``blocks: false``).

Adapted from the MIT-licensed ``axiom-mappings`` neutral cause taxonomy.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

TAXONOMY_SCHEMA = "refspec.crosswalk.taxonomy.v1"

CAUSE_ID_RE = re.compile(r"^[a-z][a-z-]*$")

#: Causes that MUST exist and MUST block serving/promotion in any valid taxonomy.
REQUIRED_BLOCKING_CAUSES: frozenset[str] = frozenset(
    {
        "local-encoding-wrong",
        "mapping-wrong",
        "unclassified",
    }
)

#: Non-blocking counterpart-departure causes (at least one must exist; default includes both).
COUNTERPART_CAUSES: frozenset[str] = frozenset(
    {
        "counterpart-differs-from-law",
        "source-differs",
    }
)


@dataclass(frozen=True, slots=True)
class DisagreementCause:
    """One cause in the neutral crosswalk disagreement taxonomy."""

    id: str
    meaning: str
    action: str
    blocks: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "meaning": self.meaning,
            "action": self.action,
            "blocks": self.blocks,
        }


DEFAULT_CAUSES: tuple[DisagreementCause, ...] = (
    DisagreementCause(
        id="counterpart-differs-from-law",
        meaning=(
            "The counterpart departs from the authoritative primary law or statute, "
            "including projecting values the law has not enacted or published."
        ),
        action="Serve the local authoritative value and file a finding against the counterpart.",
        blocks=False,
    ),
    DisagreementCause(
        id="source-differs",
        meaning=(
            "The counterpart vocabulary or registry source departs from the authoritative "
            "primary publisher record or governing specification."
        ),
        action="Serve the local authoritative value and record the counterpart source defect.",
        blocks=False,
    ),
    DisagreementCause(
        id="convention",
        meaning=(
            "Both sides state the same substantive rule or concept under different "
            "reporting conventions (rounding, unit, period, or display formatting)."
        ),
        action="None; record the documented convention.",
        blocks=False,
    ),
    DisagreementCause(
        id="local-encoding-wrong",
        meaning="The local RefSpec encoding, extraction, or representation is missing or wrong.",
        action="Fix upstream through the reviewed encoding pipeline.",
        blocks=True,
    ),
    DisagreementCause(
        id="mapping-wrong",
        meaning=(
            "The crosswalk matched the wrong counterpart identifier/cell, applied the wrong "
            "unit or period conversion, or compared non-equivalent inputs."
        ),
        action="Fix the crosswalk mapping entry.",
        blocks=True,
    ),
    DisagreementCause(
        id="unclassified",
        meaning="Not yet investigated; neither side is presumed right.",
        action="Investigate with deterministic evidence; blocks serving until classified.",
        blocks=True,
    ),
)

DEFAULT_CROSSWALK: Mapping[str, Mapping[str, str]] = {
    "oracle-disposition-kind": {
        "upstream_engine_gap": "counterpart-differs-from-law",
        "source_defect": "source-differs",
        "axiom_encoding_gap": "local-encoding-wrong",
        "local_encoding_gap": "local-encoding-wrong",
        "bridge_artifact": "mapping-wrong",
        "explained_residual": "convention",
        "unexplained": "unclassified",
    },
}


@dataclass(frozen=True, slots=True)
class DisagreementTaxonomy:
    """Validated neutral disagreement taxonomy and external vocabulary crosswalk."""

    causes: tuple[DisagreementCause, ...]
    crosswalk: Mapping[str, Mapping[str, str]]

    @property
    def cause_ids(self) -> frozenset[str]:
        return frozenset(cause.id for cause in self.causes)

    @property
    def blocking_cause_ids(self) -> frozenset[str]:
        return frozenset(cause.id for cause in self.causes if cause.blocks)

    @property
    def by_id(self) -> dict[str, DisagreementCause]:
        return {cause.id: cause for cause in self.causes}

    def get(self, cause_id: object) -> DisagreementCause | None:
        if not isinstance(cause_id, str):
            return None
        return self.by_id.get(cause_id)

    def require(self, cause_id: object) -> DisagreementCause:
        cause = self.get(cause_id)
        if cause is None:
            raise ValueError(f"unknown disagreement cause {cause_id!r}; expected one of {sorted(self.cause_ids)}")
        return cause

    def is_blocking(self, cause_id: object) -> bool:
        """Return whether ``cause_id`` blocks serving; unknown causes fail closed (True)."""
        cause = self.get(cause_id)
        return True if cause is None else cause.blocks

    def map_external_code(self, vocabulary: str, code: str) -> str:
        """Map an external tracker vocabulary code onto a canonical cause id."""
        table = self.crosswalk.get(vocabulary)
        if table is None:
            raise KeyError(f"unknown crosswalk vocabulary {vocabulary!r}")
        if code not in table:
            raise KeyError(f"unknown code {code!r} in crosswalk vocabulary {vocabulary!r}")
        return table[code]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": TAXONOMY_SCHEMA,
            "causes": [cause.to_dict() for cause in self.causes],
            "crosswalk": {vocab: dict(sorted(mapping.items())) for vocab, mapping in sorted(self.crosswalk.items())},
        }


def default_taxonomy() -> DisagreementTaxonomy:
    """Return the canonical RefSpec neutral disagreement taxonomy."""
    return DisagreementTaxonomy(
        causes=DEFAULT_CAUSES,
        crosswalk={vocab: dict(mapping) for vocab, mapping in DEFAULT_CROSSWALK.items()},
    )


def validate_taxonomy(document: Mapping[str, Any]) -> list[str]:
    """Return validation errors for a serialized taxonomy document (empty means valid)."""
    if not isinstance(document, Mapping):
        return ["taxonomy document must be a JSON object"]

    errors: list[str] = []
    allowed_top = {"schema", "causes", "crosswalk"}
    unknown_top = set(document) - allowed_top
    if unknown_top:
        errors.append(f"taxonomy has unknown top-level keys: {sorted(unknown_top)}")

    schema = document.get("schema")
    if schema is not None and schema != TAXONOMY_SCHEMA:
        errors.append(f"taxonomy schema {schema!r} is not {TAXONOMY_SCHEMA!r}")

    raw_causes = document.get("causes")
    seen_ids: dict[str, bool] = {}
    if not isinstance(raw_causes, list) or not raw_causes:
        errors.append("taxonomy `causes` must be a non-empty list")
    else:
        allowed_cause_keys = {"id", "meaning", "action", "blocks"}
        for index, row in enumerate(raw_causes):
            label = f"causes[{index}]"
            if not isinstance(row, Mapping):
                errors.append(f"{label} must be an object")
                continue
            unknown_keys = set(row) - allowed_cause_keys
            if unknown_keys:
                errors.append(f"{label} has unknown keys: {sorted(unknown_keys)}")
            cause_id = row.get("id")
            if not isinstance(cause_id, str) or not CAUSE_ID_RE.fullmatch(cause_id):
                errors.append(f"{label}.id must match ^[a-z][a-z-]*$, got {cause_id!r}")
                continue
            if cause_id in seen_ids:
                errors.append(f"{label}.id duplicates cause {cause_id!r}")
                continue
            for field_name in ("meaning", "action"):
                val = row.get(field_name)
                if not isinstance(val, str) or not val.strip():
                    errors.append(f"{label}.{field_name} must be a non-empty string")
            blocks = row.get("blocks")
            if not isinstance(blocks, bool):
                errors.append(f"{label}.blocks must be a boolean, got {blocks!r}")
                continue
            seen_ids[cause_id] = blocks

    for req_blocking in sorted(REQUIRED_BLOCKING_CAUSES):
        if req_blocking not in seen_ids:
            errors.append(f"taxonomy is missing required blocking cause {req_blocking!r}")
        elif seen_ids[req_blocking] is not True:
            errors.append(f"cause {req_blocking!r} MUST set `blocks: true` (neutral fail-closed invariant)")

    if "convention" not in seen_ids:
        errors.append("taxonomy is missing required non-blocking cause 'convention'")
    elif seen_ids["convention"] is not False:
        errors.append("cause 'convention' must set `blocks: false`")

    counterpart_present = COUNTERPART_CAUSES & set(seen_ids)
    if not counterpart_present:
        errors.append(
            f"taxonomy must define at least one counterpart-departure cause from {sorted(COUNTERPART_CAUSES)}"
        )
    for cp in sorted(counterpart_present):
        if seen_ids[cp] is not False:
            errors.append(f"cause {cp!r} must set `blocks: false`")

    raw_crosswalk = document.get("crosswalk", {})
    if not isinstance(raw_crosswalk, Mapping):
        errors.append("taxonomy `crosswalk` must be an object")
    else:
        for vocab, mapping in raw_crosswalk.items():
            if not isinstance(vocab, str) or not vocab.strip() or not isinstance(mapping, Mapping):
                errors.append(f"crosswalk[{vocab!r}] must map a vocabulary name to a code->cause object")
                continue
            for code, target in mapping.items():
                if not isinstance(code, str) or not code.strip():
                    errors.append(f"crosswalk[{vocab!r}] contains an empty code key")
                    continue
                if not isinstance(target, str) or target not in seen_ids:
                    errors.append(f"crosswalk[{vocab!r}][{code!r}] maps to unknown cause {target!r}")

    return errors


def parse_taxonomy(document: Mapping[str, Any]) -> DisagreementTaxonomy:
    """Validate and construct a :class:`DisagreementTaxonomy` from a JSON object."""
    errors = validate_taxonomy(document)
    if errors:
        raise ValueError("invalid disagreement taxonomy: " + "; ".join(errors))
    causes = tuple(
        DisagreementCause(
            id=row["id"],
            meaning=row["meaning"].strip(),
            action=row["action"].strip(),
            blocks=row["blocks"],
        )
        for row in document["causes"]
    )
    raw_crosswalk = document.get("crosswalk") or {}
    crosswalk = {vocab: dict(mapping) for vocab, mapping in raw_crosswalk.items()}
    return DisagreementTaxonomy(causes=causes, crosswalk=crosswalk)


def load_taxonomy(path: str | Path) -> DisagreementTaxonomy:
    payload = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )
    return parse_taxonomy(payload)


def blocking_findings(
    findings: Iterable[Mapping[str, Any]],
    taxonomy: DisagreementTaxonomy | None = None,
) -> list[Mapping[str, Any]]:
    """Return every finding whose cause blocks serving (including unknown or missing causes)."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    return [row for row in findings if not isinstance(row, Mapping) or tax.is_blocking(row.get("cause"))]
