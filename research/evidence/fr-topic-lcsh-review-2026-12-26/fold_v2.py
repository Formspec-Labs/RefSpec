"""Rebuild the REF-092 evidence offline. See README.md for pinned inputs and invocation."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from refspec.atlas.v3_registry_alignments_subject import (
    DEFAULT_SOURCE_ROOT,
    FR_TOPIC_LCSH_POLICY,
    FR_TOPIC_PREFIX,
    FR_TOPIC_RELEASE_IRI,
    LCSH_BULK_FILENAME,
    LCSH_BULK_SHA256,
    check_fr_topic_graph,
    fr_heading_valid,
    fr_topic_admission,
    fr_topic_controls_pass,
)
from refspec.atlas.v3_registry_large import load_federal_register_topics_release
from refspec.atlas.v3_source_data import canonical_digest

HERE = Path(__file__).resolve().parent
BASE = "http://id.loc.gov/authorities/subjects/"
TOPIC = "first-round-nonanthropic"
PAIR = "settling-round-nonanthropic"
# The historical record gives model names, but no version, thread IDs or usage.
PASSES = {
    "first-round-a": ("anthropic", "Claude Opus"),
    "first-round-b": ("anthropic", "Claude Sonnet"),
    "settling-round": ("anthropic", "Claude Opus"),
    TOPIC: ("openai", "gpt-6.2-sol"),
    PAIR: ("openai", "gpt-6.2-sol"),
}
RELATIONS = {"same", "near_same", "broader", "narrower"}
OUTCOMES = {"unrelated": "rejects", "insufficient_evidence": "abstains"}
DIRECTIONS = {"broader": "target_is_broader", "narrower": "target_is_narrower"}
MASK = {
    "packet": "pairs-1.md",
    "row": 2,
    "topic": "Employment",
    "heading": "sh99005236",
    "reason": "MARC 180 subdivision excluded 2026-12-28, MADS/RDF line 517795",
}


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encoded(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def tsv(rows, fields):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields.split(), delimiter="\t", lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


def read_packets(key):
    """Bind each printed letter and label to the sealed row, before consulting any votes."""
    packets, names, labels = {}, {}, {}
    for kind, stem, count in (("topics", "packet", 8), ("pairs", "pairs", 2)):
        rows = key[kind]
        for i in range(1, count + 1):
            name = f"{stem}-{i}.md"
            data = (HERE / "blind" / name).read_text()
            parts = re.split(r"^## (\d+)\. ", data, flags=re.MULTILINE)
            for row, body in zip(parts[1::2], parts[2::2], strict=True):
                entry = rows[row]
                topic = entry["topic"]
                title = body.splitlines()[0]
                if names.setdefault(topic, title) != title or (kind, int(row)) in packets:
                    raise ValueError(f"Repeated row or inconsistent topic {name} {row}")
                packets[kind, int(row)] = name
                if kind == "topics":
                    items = re.findall(r"^([a-j])\. (.*)$", body, re.MULTILINE)
                    if "".join(c for c, _ in items) != "abcdefghij"[: len(entry["headings"])]:
                        raise ValueError(f"Printed candidates differ from key at {row}")
                    pairs = zip(entry["headings"], (x for _, x in items), strict=True)
                else:
                    pairs = [(entry["heading"], re.search(r"^Heading: (.*)$", body, re.MULTILINE)[1])]
                for code, text in pairs:
                    label = text.split(" [variants: ")[0]
                    if labels.setdefault(code, label) != label:
                        raise ValueError(f"Conflicting packet labels for {code}")
    if len(names) != 1044 or len(packets) != 1315:
        raise ValueError("Unexpected packet coverage")
    return packets, names, labels


def answers(path, rows, pair):
    seen = {}
    for i, line in enumerate(path.read_bytes().splitlines(keepends=True), 1):
        row = json.loads(line)
        if type(row["row"]) is not int or row["row"] != i or not 0 < len(row["why"].split()) < 15:
            raise ValueError(f"Invalid row or reason at {path.name} {i}")
        if pair:
            if set(row) != {"row", "verdict", "why"} or row["verdict"] not in RELATIONS | {"related", *OUTCOMES}:
                raise ValueError(f"Invalid verdict at {path.name} {i}")
        else:
            if set(row) != {"row", "picks", "missing", "why"}:
                raise ValueError(f"Invalid keys at {path.name} {i}")
            letters = set("abcdefghij"[: len(rows[str(i)]["headings"])])
            for field, limit in (("picks", 3), ("missing", 2)):
                entries = row[field]
                if (
                    not isinstance(entries, list)
                    or len(entries) > limit
                    or len({e[0] for e in entries}) != len(entries)
                ):
                    raise ValueError(f"Invalid {field} at {path.name} {i}")
                for value, relation in entries:
                    if not value.strip() or relation not in RELATIONS or (field == "picks" and value not in letters):
                        raise ValueError(f"Invalid candidate at {path.name} {i}")
        seen[i] = row
    if set(map(str, seen)) != rows.keys() or len(seen) != (223 if pair else 1092):
        raise ValueError(f"Incomplete coverage in {path.name}")
    return seen


def check_sessions(run, packets):
    """Reconstruct prompts and verify every accepted response slice, including retries."""
    if (run["provider"], run["model"], run["sandbox"]) != ("openai", "gpt-6.2-sol", "read-only"):
        raise ValueError("Wrong independent model or sandbox")
    lines = {
        kind: (HERE / f"answers/{stem}.jsonl").read_bytes().splitlines(keepends=True)
        for kind, stem in (("topics", TOPIC), ("pairs", PAIR))
    }
    sessions = {}
    if len({s["threadId"] for s in run["sessions"]}) != len(run["sessions"]):
        raise ValueError("Judge session reused")
    if sum(s["runtimeNs"] for s in run["sessions"]) != run["elapsedProcessNs"]:
        raise ValueError("Runtime totals differ")
    usage = Counter()
    for session in run["sessions"]:
        packet, brief = session["packet"], session["brief"]
        kind = "topics" if packet.startswith("packet-") else "pairs"
        if brief != f"brief-{kind}.md" or session["exitCode"] != 0:
            raise ValueError("Wrong packet brief or unsuccessful judge")
        prompt = (
            session["instruction"]
            + brief
            + "\n"
            + (HERE / "blind" / brief).read_text()
            + "\n"
            + packet
            + "\n"
            + (HERE / "blind" / packet).read_text()
        ).encode()
        if digest(prompt) != "sha256:" + session["promptSha256"]:
            raise ValueError(f"Prompt changed for {packet}")
        first, last = session["rowRange"]
        ids = session.get("retryRows", range(first, last + 1))
        accepted = [i for i in ids if i not in session["invalidOrMissingRows"]]
        content = b"".join(lines[kind][i - 1] for i in accepted)
        if digest(content) != "sha256:" + session["acceptedRowsSha256"]:
            raise ValueError(f"Response changed for {packet}")
        discarded = {json.loads(line)["row"]: line.encode() + b"\n" for line in session.get("discardedLines", [])}
        original = b"".join(discarded.get(i, lines[kind][i - 1]) for i in ids).removesuffix(b"\n")
        if digest(original) != "sha256:" + session["responseSha256"]:
            raise ValueError(f"Original response changed for {packet}")
        for i in accepted:
            if packets[kind, i] != packet or (kind, i) in sessions:
                raise ValueError(f"Duplicated or misplaced answer at {packet} {i}")
            sessions[kind, i] = session
        usage.update(session["usage"])
    if sessions.keys() != packets.keys() or dict(usage) != run["usage"]:
        raise ValueError("Session coverage or token totals differ")
    return sessions


def authority(node, line):
    refs = node.get("madsrdf:isMemberOfMADSCollection", [])
    collections = sorted(r["@id"].removeprefix(BASE) for r in (refs if isinstance(refs, list) else [refs]))
    tag = node.get("bflc:marcKey", "")[:3]
    record = {
        "label": node["madsrdf:authoritativeLabel"]["@value"],
        "marc": tag,
        "line": line,
        "collections": collections,
        "types": node["@type"],
    }
    record["valid"] = fr_heading_valid(record, record["label"])
    return record


def read_authorities(path, labels, suggested):
    """Keep authoritative spellings for mapping and allow case-insensitive control replay."""
    import orjson

    with path.open("rb") as source:
        if "sha256:" + hashlib.file_digest(source, "sha256").hexdigest() != LCSH_BULK_SHA256:
            raise ValueError("Wrong Library of Congress edition")
    suggested = {label.strip().lower() for label in suggested}
    records, by_label = {}, defaultdict(list)
    with gzip.open(path) as source:
        for line, raw in enumerate(source, 1):
            for node in orjson.loads(raw)["@graph"]:
                uri = node.get("@id", "")
                if "madsrdf:authoritativeLabel" not in node or not uri.startswith(BASE + "sh"):
                    continue
                code = uri.removeprefix(BASE)
                label = node["madsrdf:authoritativeLabel"]["@value"]
                if code not in labels and label.strip().lower() not in suggested:
                    continue
                if code in records or labels.get(code, label) != label:
                    raise ValueError(f"Conflicting authority or label for {code} at line {line}")
                records[code] = authority(node, line)
                if records[code]["valid"]:
                    by_label[label].append(code)
    return records, {label: codes[0] for label, codes in by_label.items() if len(codes) == 1}


def verify_admitted(path, admitted, records):
    """Give the sealed verifier its expected path entirely in memory."""
    spec = importlib.util.spec_from_file_location("verified_lcsh", HERE / "verify_headings.py")
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    # zipfile.Path supports the verifier's (HERE / "matches.tsv").open()
    # without changing its code, patching global I/O or creating a directory.
    with zipfile.ZipFile(io.BytesIO(), "w") as archive:
        archive.writestr("matches.tsv", tsv(admitted, "heading heading_name"))
        verifier.HERE = zipfile.Path(archive)
        verified = csv.DictReader(io.StringIO(verifier.verified(path)), delimiter="\t")
        actual = {r["heading"]: (r["marc"], int(r["line"])) for r in verified}
    expected = {r["heading"]: (records[r["heading"]]["marc"], records[r["heading"]]["line"]) for r in admitted}
    if actual != expected:
        raise ValueError("Authority checks disagree")
    return len(actual)


def choices(row, entry, by_label):
    for letter, relation in row["picks"]:
        yield entry["headings"][ord(letter) - ord("a")], relation, "pick", letter
    for label, relation in row["missing"]:
        yield by_label.get(label), relation, "missing", label


def chosen_set(entry, answer, control_labels):
    """Compare a judge's selections by ID, falling back to an unresolved label only in controls."""
    chosen = {("id", entry["headings"][ord(letter) - ord("a")]) for letter, _ in answer["picks"]}
    for label, _ in answer["missing"]:
        label = label.strip().lower()
        code = control_labels.get(label)
        chosen.add(("id", code) if code else ("label", label))
    return chosen


def removed_recovery(entry, answer, real_id, real, ordinary_answer, records, control_labels):
    selected = chosen_set(entry, answer, control_labels)
    repeated = selected & chosen_set(real, ordinary_answer, control_labels)
    dropped = set(real["headings"]).difference(entry["headings"])
    return {
        "realRow": real_id,
        "sameJudgeChoices": [{"kind": kind, "value": value} for kind, value in sorted(repeated)],
        "sameJudgeAuthorizedIds": sorted(v for k, v in repeated if k == "id" and records[v]["valid"]),
        "exactDroppedHeadings": sorted(v for k, v in selected if k == "id" and v in dropped and records[v]["valid"]),
    }


def score_controls(key, votes, records, by_label):
    # Normalization belongs only to the historical control. Mapping votes still
    # require an exact, unique authoritative label.
    control_labels = {}
    for label, code in by_label.items():
        normalized = label.strip().lower()
        if control_labels.setdefault(normalized, code) != code:
            control_labels[normalized] = None
    real_rows = {}
    for row_id, entry in key["topics"].items():
        if entry["kind"] == "real":
            if entry["topic"] in real_rows:
                raise ValueError(f"Duplicate ordinary topic at row {row_id}")
            real_rows[entry["topic"]] = (int(row_id), entry)
    checks = []
    for kind, stem in (("topics", TOPIC), ("pairs", PAIR)):
        for i, row in votes[stem].items():
            entry = key[kind][str(i)]
            group = entry["kind"]
            if group in {"real", "disputed"}:
                continue
            if kind == "pairs" and i == 2:
                if group != "agreed" or entry["heading"] != MASK["heading"] or records[entry["heading"]]["valid"]:
                    raise ValueError("Employment control mask drifted")
                continue
            check = {"group": group, "row": i}
            if group == "foreign":
                passed = not row["picks"]
            elif group == "removed":
                real_id, real = real_rows[entry["topic"]]
                check.update(
                    removed_recovery(entry, row, real_id, real, votes[TOPIC][real_id], records, control_labels)
                )
                passed = bool(check["sameJudgeChoices"])
            elif group == "random":
                passed = row["verdict"] in OUTCOMES
            elif group == "agreed":
                passed = records[entry["heading"]]["valid"] and row["verdict"] in RELATIONS
            else:
                raise ValueError(f"Unexpected control group {group}")
            check["passed"] = passed
            checks.append(check)
    if Counter(x["group"] for x in checks) != {"removed": 24, "foreign": 24, "random": 16, "agreed": 23}:
        raise ValueError("Planted controls changed")
    fp = sum(not x["passed"] for x in checks if x["group"] in {"random", "foreign"})
    removed = [x for x in checks if x["group"] == "removed"]

    def recovery(field):
        return {"numerator": sum(bool(x[field]) for x in removed), "denominator": len(removed)}

    historical = recovery("sameJudgeChoices")
    tp = historical["numerator"] + sum(x["passed"] for x in checks if x["group"] == "agreed")
    score = {
        "removedHistoricalSameJudge": historical,
        "removedSameJudgeAuthorizedLcshId": recovery("sameJudgeAuthorizedIds"),
        "removedExactDroppedId": recovery("exactDroppedHeadings"),
        "negativeCount": 40,
        "falsePositives": fp,
        "precision": (40 - fp) / 40,
        "precisionDefinition": "Fraction of negative controls correctly rejected (specificity)",
        "positivePredictiveValue": tp / (tp + fp) if tp + fp else None,
        "positiveCount": 47,
        "truePositives": tp,
        "recall": tp / 47,
        "threshold": 0.95,
    }
    return {
        "score": score,
        "passed": fr_topic_controls_pass(score),
        "mask": MASK,
        "checks": checks,
        "criteria": {
            "foreign": "Any listed pick fails the row.",
            "random": "Only unrelated or insufficient_evidence passes.",
            "removedHistoricalSameJudge": "Repeat this judge's choice on the ordinary row by ID or unresolved label. Trim and lowercase suggestions before unique authorized label lookup.",
            "removedSameJudgeAuthorizedLcshId": "Repeat an authorized ID chosen by this judge on the ordinary row.",
            "removedExactDroppedId": "Recover an authorized ID present in the ordinary row and absent from the control candidates.",
            "agreed": "Recognize a mappable relation to the authorized target. Direction is checked separately in the universal fold.",
        },
    }


def validations(key, votes, sessions, packets, inputs, by_label):
    support = defaultdict(list)
    unresolved = []
    for stem, (provider, model) in PASSES.items():
        pair = stem.startswith("settling")
        kind = "pairs" if pair else "topics"
        source = f"answers/{stem}.jsonl"
        for i, row in votes[stem].items():
            entry = key[kind][str(i)]
            # Foreign, removed and random rows test the reviewer only. Agreed
            # pair repeats are real, explicit judgments on the same candidate.
            if entry["kind"] not in {"real", "disputed", "agreed"}:
                continue
            packet = packets[kind, i]
            session = sessions[kind, i] if provider == "openai" else None
            question = canonical_digest(
                {"brief": inputs[f"blind/brief-{kind}.md"], "packet": inputs["blind/" + packet], "row": i}
            )
            info = {
                "actor": session["threadId"] if session else f"{stem}/{packet}",
                "group": provider,
                "provider": provider,
                "model": model,
                "packet": packet,
                "row": i,
                "answerFile": source,
                "why": row["why"],
                "questionDigest": question,
                "responseDigest": "sha256:" + session["responseSha256"] if session else inputs[source],
            }
            entries = (
                [(entry["heading"], row["verdict"], "pair", entry["heading"])]
                if pair
                else choices(row, entry, by_label)
            )
            for code, verdict, method, value in entries:
                validation = {
                    **info,
                    "method": method,
                    "value": value,
                    "verdictRelation": DIRECTIONS.get(verdict, verdict),
                    "outcome": OUTCOMES.get(verdict, "supports"),
                }
                if code:
                    support[entry["topic"], code].append(validation)
                else:
                    unresolved.append({"topic": entry["topic"], **validation})
    return support, unresolved


def candidates(support, historical, names, records):
    rows = []
    for topic, code in sorted(support.keys() | historical.keys()):
        answers_for_pair = support.get((topic, code), [])
        previous = historical.get((topic, code), {})
        record = records[code]
        decision = fr_topic_admission(topic, code, record["label"], record, answers_for_pair)
        if previous.get("agreed") == "weaker" and decision["reason"] != "verdictDisagreement":
            raise ValueError(f"Lost directional dissent for {topic} {code}")
        rows.append(
            {
                "topic": topic,
                "topic_name": names[topic],
                "heading": code,
                "heading_name": record["label"],
                "historicalBasis": previous.get("agreed", ""),
                "historicalRelation": previous.get("relation", ""),
                "proposedRelation": "skos:closeMatch",
                **decision,
                "validations": answers_for_pair,
            }
        )
    return rows


def tables(rows):
    admitted, refused = [], []
    for item in rows:
        rel = (item["adjudicatedRelation"] or "").removeprefix("skos:")
        verdicts = sorted({v["verdictRelation"] for v in item["validations"]})
        row = {**item, "relation": rel, "verdicts": ",".join(verdicts)}
        (refused if item["reason"] else admitted).append(row)
    fields = "topic topic_name relation heading heading_name"
    return admitted, {
        "admitted-v2.tsv": tsv(admitted, fields),
        "disagreements-v2.tsv": tsv(
            refused, fields + " reason verdicts historicalBasis historicalRelation adjudicatedRelation usageEligibility"
        ),
    }


def build(path, run):
    key = json.loads((HERE / "key.json").read_bytes())
    packets, names, labels = read_packets(key)
    fr = load_federal_register_topics_release(path.with_name("federal-register-topics-zyte.json"))
    if fr.atlas_release_iri != FR_TOPIC_RELEASE_IRI or {FR_TOPIC_PREFIX + k: v for k, v in names.items()} != {
        resource.iri: resource.labels[0].value for resource in fr.resources
    }:
        raise ValueError("Federal Register IDs or labels changed")
    sessions = check_sessions(run, packets)
    votes = {}
    for stem in PASSES:
        pair = stem.startswith("settling")
        votes[stem] = answers(HERE / f"answers/{stem}.jsonl", key["pairs" if pair else "topics"], pair)
    historical = {}
    with (HERE / "matches.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if (
                labels.setdefault(row["heading"], row["heading_name"]) != row["heading_name"]
                or names[row["topic"]] != row["topic_name"]
            ):
                raise ValueError("Historical label mismatch")
            historical[row["topic"], row["heading"]] = row
    suggested = {label for v in votes.values() for row in v.values() for label, _ in row.get("missing", [])}
    records, by_label = read_authorities(path, labels, suggested)
    controls = score_controls(key, votes, records, by_label)
    controls["run"] = run
    outputs = {"controls-v2.json": encoded(controls)}
    if not controls["passed"]:
        return outputs
    files = [
        "unmatched.tsv",
        "key.json",
        "matches.tsv",
        "verified-headings.tsv",
        "verify_headings.py",
        *(f"answers/{stem}.jsonl" for stem in PASSES),
        *(f"blind/{name}" for name in {*packets.values(), "brief-topics.md", "brief-pairs.md"}),
    ]
    inputs = {name: digest((HERE / name).read_bytes()) for name in files}
    inputs[LCSH_BULK_FILENAME] = LCSH_BULK_SHA256
    inputs[fr.inputs[0].path.name] = fr.inputs[0].sha256
    support, unresolved = validations(key, votes, sessions, packets, inputs, by_label)
    rows = candidates(support, historical, names, records)
    admitted, table_files = tables(rows)
    outputs.update(table_files)
    verified = verify_admitted(path, admitted, records)
    check_fr_topic_graph([(r["topic"], r["relation"], r["heading"]) for r in admitted])
    inputs.update({name: digest(data) for name, data in outputs.items()})
    # Preserve control selections for all three replays, including rejected picks.
    control_codes = {
        code
        for stem in ("first-round-a", "first-round-b", TOPIC)
        for i, row in votes[stem].items()
        if (entry := key["topics"][str(i)])["kind"] == "removed"
        for code, *_ in choices(row, entry, by_label)
        if code
    }
    bundle = {
        "schemaVersion": "2.0",
        "eligibilityPolicy": FR_TOPIC_LCSH_POLICY,
        "protocol": "v2",
        "inputs": inputs,
        "controlScore": controls["score"],
        "candidates": rows,
        "unresolvedSuggestions": unresolved,
        "authorities": {code: records[code] for code in {r["heading"] for r in rows} | control_codes},
        "verification": {"distinctAdmittedHeadings": verified, "s27Cycles": 0, "s46Conflicts": 0},
        "admittedByRelation": Counter(r["relation"] for r in admitted),
        "withheldByReason": Counter(r["reason"] for r in rows if r["reason"]),
    }
    outputs["crosswalk-bundle-v2.json"] = encoded(bundle)
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lcsh", type=Path, default=os.getenv("REFSPEC_LCSH_MADSRDF_PATH", DEFAULT_SOURCE_ROOT / LCSH_BULK_FILENAME)
    )
    parser.add_argument("--check", action="store_true", help="Compare all rebuilt outputs without writing")
    args = parser.parse_args()
    run = json.loads((HERE / "controls-v2.json").read_bytes())["run"]
    outputs = build(args.lcsh, run)
    for name, data in outputs.items():
        if args.check:
            if (HERE / name).read_bytes() != data:
                raise ValueError(f"Rebuilt evidence differs for {name}")
        else:
            (HERE / name).write_bytes(data)
        print(name, digest(data))
    if "crosswalk-bundle-v2.json" not in outputs:
        raise SystemExit("Planted controls failed. No promotion.")


if __name__ == "__main__":
    main()
