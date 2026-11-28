"""Freeze the pre-civic spelling verdicts from base 56f4e45d."""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Sequence

from test_atlas_vocabulary_pack import _write_compact_fixture

from refspec.atlas.vocabulary_pack import (
    AtlasVocabularyPack,
    _damerau_levenshtein,
    _trigram_dice,
    build_vocabulary_pack,
    normalize_text,
)


def _base_spell_correct_tokens(
    self: AtlasVocabularyPack,
    tokens: Sequence[str],
    *,
    con: sqlite3.Connection | None = None,
) -> list[str] | None:
    """Zero-ML spelling correction against real vocabulary words in ``vocab_terms_trigram``.

    Enforces ``len(tok) >= 6``, ``trigram_dice(tok, cand) >= 0.55``, and
    ``doc_freq >= 2 or (dist == 1 and dice >= 0.60)`` so short nonsense queries
    (``"qwert"``, ``"plonk"``, ``"snark"``, ``"grump"``) abstain cleanly.
    """

    if not tokens:
        return None
    corrected: list[str] = []
    changed = False
    with contextlib.nullcontext(con) if con is not None else self._pool.borrow() as active_con:
        for raw_tok in tokens:
            tok = normalize_text(raw_tok)
            if active_con.execute("SELECT 1 FROM vocab_terms WHERE term = ?", (tok,)).fetchone() is not None:
                corrected.append(tok)
                continue
            if len(tok) < 6:
                return None
            max_dist = 1 if len(tok) <= 8 else 2
            q_tris = list(dict.fromkeys(tok[i : i + 3] for i in range(len(tok) - 2)))
            if not q_tris:
                return None
            tri_expr = " OR ".join('"' + t.replace('"', '""') + '"' for t in q_tris[:12])
            cand_rows = active_con.execute(
                """
                SELECT v.term, v.doc_freq
                FROM vocab_terms_trigram t
                JOIN vocab_terms v ON v.tid = t.rowid
                WHERE vocab_terms_trigram MATCH ?
                  AND length(v.term) BETWEEN ? AND ?
                ORDER BY bm25(vocab_terms_trigram)
                LIMIT 80
                """,
                (tri_expr, len(tok) - max_dist, len(tok) + max_dist),
            ).fetchall()

            best_term: str | None = None
            best_key: tuple[int, float, int, str] | None = None
            for cand_term, df in cand_rows:
                cand_norm = normalize_text(str(cand_term))
                dist = _damerau_levenshtein(tok, cand_norm, max_dist)
                if dist > max_dist:
                    continue
                dice = _trigram_dice(tok, cand_norm)
                if dice < 0.55:
                    continue
                df_int = int(df)
                if df_int < 2 and not (dist == 1 and dice >= 0.60):
                    continue
                key = (dist, -dice, -df_int, cand_norm)
                if best_key is None or key < best_key:
                    best_key = key
                    best_term = str(cand_term)
            if best_term is None:
                return None
            corrected.append(best_term)
            changed = True
    return corrected if changed else None


def test_legacy_spelling_matches_pre_civic_oracle(tmp_path):
    source, pin = _write_compact_fixture(
        tmp_path / "view", extra_fr_labels=(("urn:ref:test:fiscal", "Fiscal"),),
    )
    path = tmp_path / "legacy.sqlite"
    manifest = build_vocabulary_pack(source, path, trusted_manifest_digest=pin)
    with AtlasVocabularyPack.open(path, trusted_pack_digest=manifest.pack_sha256) as pack:
        for tokens in (
            [], ["fiscal"], ["fisxal"], ["medciare"], ["flood", "insurence"],
            ["flood", "flood", "insurence"], ["plonk"], ["snark"], ["zibblewump"],
            ["fisxal", "flarnok"], ["fivxal"], ["fisxalz"], ["fiscal", "medciare"],
        ):
            assert pack._spell_correct_tokens(tokens) == _base_spell_correct_tokens(pack, tokens)
        assert _base_spell_correct_tokens(pack, ["fisxal"]) == ["fiscal"]
        corrected = pack.lookup_with_meta_sync("fisxal")
        assert corrected["correctedQuery"] == "fiscal"
        assert corrected["concepts"][0]["label"] == "Fiscal"
