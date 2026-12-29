"""Run blind Codex packets or seal the independently collected Gemini batches."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from refspec.registry.infrastructure.artifact_serialization import (
    canonical_json_bytes,
    canonical_jsonl_bytes,
    sha256_digest,
)

from .build_packets import HERE, ROOT, source_root

VERDICTS = frozenset(
    {
        "same",
        "near_same",
        "target_is_broader",
        "target_is_narrower",
        "related",
        "unrelated",
        "insufficient_evidence",
    }
)
JUDGES = {
    "codex-sol": {
        "provider": "openai",
        "model": "gpt-6.2-sol",
        "actor": "urn:ref:judge:openai:gpt-6.2-sol",
    },
    "gemini-neon-high": {
        "provider": "google",
        "model": "gemini-4-neon-high",
        "actor": "urn:ref:judge:google:gemini-4-neon-high",
    },
}
CODEX = (
    "codex",
    "exec",
    "-m",
    JUDGES["codex-sol"]["model"],
    "-s",
    "read-only",
    "-c",
    'service_tier="fast"',
    "-c",
    'model_reasoning_effort="medium"',
    "-c",
    'web_search="disabled"',
    "--skip-git-repo-check",
    "--ignore-user-config",
    "--ignore-rules",
    "--ephemeral",
    "--disable",
    "hooks",
    "--disable",
    "shell_tool",
    "--enable",
    "skip_host_skill_discovery",
    "--json",
    "-",
)
# The first three exports supplied the agency receipts. Batch 3 also held
# two superseded hub packets, which are outside its retained range.
GEMINI_AGENCY_BATCHES = (
    ("c1e43080-a26f-4df3-9b24-cfcc1b9bcaca", "99acafa0967efba958442d1a791e0a6423bd04131775ba549992a99fdfcbf52f"),
    ("6a3b268c-24df-49d0-bf49-290a79bc93aa", "58025be0f12071a9a791376037e2ff023e09da0ba61a39e8cd0bb3376798fd2a"),
    ("265fa89a-9490-48fa-8963-ad0fd740bbb8", "94c4b1464e9a964e1207203b618a60a85427d2e0779f62b4d8bb1b58f8e1dc32"),
)
GEMINI_HUB_BATCHES = (
    (
        "A",
        "fr-topic",
        1,
        4,
        "5d738422-b9b8-4c6e-8778-b3c73e5a6eee",
        "00bde97a7619e6306dff180f3867078e8668955e7a6b43c21c63e40b6cd77138",
    ),
    (
        "B",
        "fr-topic",
        5,
        8,
        "0a64eb2b-5161-4ac8-881f-1f32b23b259d",
        "e8b0032a4db70b437b12c6fa5a74e82b7005eff005acf8cd12970c11a2af4e28",
    ),
    (
        "C",
        "fr-topic",
        9,
        11,
        "5fef7e50-02c2-402c-a8cc-eca9157765fa",
        "4d2045ebf4dbedee6251bba73fe7633f747d16312af9fde7be4370997433da50",
    ),
    (
        "D",
        "lcsh",
        1,
        4,
        "e6c5fb49-79ad-417a-8109-c24859dbe355",
        "160e518ff2598325b665eb0cc90794dca018972232a93dcdde4976073b1444d3",
    ),
    (
        "E",
        "lcsh",
        5,
        8,
        "5693f7e6-5b79-4825-9625-c3a70d7f67d7",
        "666e4ee7d325f943adce7c3bf3589210fefebc74312cf3d3d13344b895031439",
    ),
    (
        "F",
        "lcsh",
        9,
        11,
        "daad730f-ade5-4c33-8821-af0d23978f70",
        "a2ae580de47bd4ad0c2c74aa7d41b715e25508d8a1455bbc0b961ab148430253",
    ),
)
SESSION_PREFIX = "refspec-civic-judge-"


def strict_json(payload: bytes | str):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Repeated JSON field: {key}")
            result[key] = value
        return result

    return json.loads(payload, object_pairs_hook=unique_object)


def expected_pairs(packet: dict) -> dict[str, list[str]]:
    return {row: sorted(item["candidates"]) for row, item in packet["rows"].items()}


def validate_response(answer, expected: dict[str, list[str]]) -> None:
    if not isinstance(answer, dict) or answer.keys() != expected.keys():
        raise ValueError("Response rows differ from the packet")
    for row, letters in expected.items():
        verdicts = answer[row]
        if (
            not isinstance(verdicts, list)
            or len(verdicts) != len(letters)
            or any(not isinstance(verdict, str) or verdict not in VERDICTS for verdict in verdicts)
        ):
            raise ValueError(f"Invalid verdict coverage for {row}")


def fresh_session(brief: bytes, packet: bytes) -> tuple[str, str]:
    """Permit only this session's packet and keep all private project inputs out of reach."""
    with TemporaryDirectory(prefix=SESSION_PREFIX, dir="/private/tmp") as directory:
        workspace = Path(directory)
        for name, data in (("brief.txt", brief), ("packet.json", packet)):
            path = workspace / name
            path.write_bytes(data)
            path.chmod(0o444)
        workspace.chmod(0o555)
        blocked = {ROOT, source_root().resolve()}
        if roster_root := os.environ.get("CIVIC_SPINE_ROSTER_ROOT"):
            blocked.add(Path(roster_root).resolve())
        suppress_project_reads = "\n".join(
            f"(deny file-read* (subpath {json.dumps(str(path))}))" for path in sorted(blocked)
        )
        profile = f"""(version 1)
(allow default)
{suppress_project_reads}
(deny file-read* (require-all (regex #"^(/private)?/tmp/{SESSION_PREFIX}")
    (require-not (subpath {json.dumps(directory)}))))
(deny file-write* (subpath {json.dumps(directory)}))
"""
        env = {
            name: value
            for name, value in os.environ.items()
            if name in {"PATH", "HOME", "USER", "LOGNAME", "TERM", "LANG", "TMPDIR", "CODEX_HOME"}
        }
        try:
            result = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", profile, *CODEX],
                cwd=workspace,
                env=env,
                input=brief + b"\n\n" + packet,
                capture_output=True,
                timeout=270,
                check=False,
            )
        finally:
            workspace.chmod(0o755)
    if result.returncode:
        raise ValueError(f"Codex exited with status {result.returncode}")
    events = [strict_json(line) for line in result.stdout.splitlines() if line]
    if any(
        event["type"] in {"error", "turn.failed"}
        or event.get("item", {}).get("type")
        in {"command_execution", "mcp_tool_call", "web_search", "collab_tool_call", "file_change"}
        for event in events
    ):
        raise ValueError("Codex ran a tool or the session failed")
    if sum(event["type"] == "turn.completed" for event in events) != 1:
        raise ValueError("Codex did not complete the turn")
    messages = [
        event["item"]["text"]
        for event in events
        if event["type"] == "item.completed" and event["item"]["type"] == "agent_message"
    ]
    if not messages:
        raise ValueError("Codex produced no final response")
    return messages[-1], next(event["thread_id"] for event in events if event["type"] == "thread.started")


def packet_receipt(judge: str, key: dict, name: str, answer: dict, session: str, attested_at: str) -> dict:
    packet = key["packets"][name]
    validate_response(answer, expected_pairs(packet))
    return {
        **JUDGES[judge],
        "packet": name,
        "packetSha256": packet["sha256"],
        "briefSha256": key["briefSha256"],
        "responseSha256": sha256_digest(canonical_json_bytes(answer)),
        "session": session,
        "attestedAt": attested_at,
        "answers": answer,
    }


def run_packet(key: dict, name: str, brief: bytes, packet: bytes) -> dict:
    reply, session = fresh_session(brief, packet)
    return packet_receipt(
        "codex-sol", key, name, strict_json(reply), session, datetime.now(UTC).isoformat(timespec="seconds")
    )


def gemini_hub_batches():
    for batch, prefix, first, last, session, digest in GEMINI_HUB_BATCHES:
        names = tuple(f"{prefix}-{n:02d}.json" for n in range(first, last + 1))
        yield batch, session, "sha256:" + digest, names


def gemini_provenance(key: dict) -> dict[str, tuple[str, str]]:
    provenance = {
        f"agency-{n:02d}.json": (session, "sha256:" + digest)
        for (session, digest), numbers in zip(
            GEMINI_AGENCY_BATCHES, (range(1, 5), range(5, 9), range(9, 11)), strict=True
        )
        for n in numbers
    }
    for _, session, digest, names in gemini_hub_batches():
        for name in names:
            if name in provenance:
                raise ValueError(f"Gemini batch repeats a packet: {name}")
            provenance[name] = (session, digest)
    if provenance.keys() != key["packets"].keys():
        raise ValueError("Gemini batch inventory differs from the key")
    return provenance


def seal_gemini(key: dict, batch_dir: Path, blind_dir: Path) -> list[dict]:
    packets = {name: key["packets"][name] for _, _, _, names in gemini_hub_batches() for name in names}
    if {path.name for path in blind_dir.iterdir()} != {"brief.txt", *packets}:
        raise ValueError("Gemini staging directory differs from the sealed hub packet inventory")
    for name, expected in [("brief.txt", key["briefSha256"]), *((n, p["sha256"]) for n, p in packets.items())]:
        sealed = (HERE / "blind" / name).read_bytes()
        if sha256_digest(sealed) != expected or (blind_dir / name).read_bytes() != sealed:
            raise ValueError(f"Gemini staged input differs from the sealed input: {name}")
    receipts = []
    for index, session, digest, names in gemini_hub_batches():
        path = batch_dir / f"w4b_gemini_v2_batch{index}.json"
        with path.open("rb") as stream:
            raw = stream.read()
            attested_at = datetime.fromtimestamp(os.fstat(stream.fileno()).st_mtime, UTC).isoformat(timespec="seconds")
        if sha256_digest(raw) != digest:
            raise ValueError(f"Gemini raw batch {index} SHA-256 differs from its pin")
        batch = strict_json(raw)
        if batch.keys() != set(names):
            raise ValueError(f"Gemini batch {index} covers different packets")
        for name in names:
            receipt = packet_receipt("gemini-neon-high", key, name, batch[name], f"{session}:{name}", attested_at)
            receipts.append({**receipt, "batchSession": session, "rawBatchSha256": digest})
    return receipts


def read_answers(path: Path, judge: str, key: dict, *, complete: bool) -> dict:
    results = {}
    sessions = set()
    if not path.exists():
        if complete:
            raise ValueError(f"Missing judge evidence: {judge}")
        return results
    batches = gemini_provenance(key) if judge == "gemini-neon-high" else {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = strict_json(line)
        name = row["packet"]
        if name not in key["packets"] or name in results or row["session"] in sessions or not row["session"]:
            raise ValueError(f"Unknown or repeated packet/session in {judge}: {name}")
        if any(row.get(field) != value for field, value in JUDGES[judge].items()):
            raise ValueError(f"Wrong judge identity for {judge}: {name}")
        if row["packetSha256"] != key["packets"][name]["sha256"] or row["briefSha256"] != key["briefSha256"]:
            raise ValueError(f"Judge evidence is for a different packet or brief: {name}")
        if name in batches:
            session, digest = batches[name]
            if (row.get("batchSession"), row.get("rawBatchSha256"), row["session"]) != (
                session,
                digest,
                f"{session}:{name}",
            ):
                raise ValueError(f"Incorrect Gemini batch provenance: {name}")
        if row["responseSha256"] != sha256_digest(canonical_json_bytes(row["answers"])):
            raise ValueError(f"Corrupted response for {judge}: {name}")
        validate_response(row["answers"], expected_pairs(key["packets"][name]))
        sessions.add(row["session"])
        results[name] = row
    if complete and results.keys() != key["packets"].keys():
        raise ValueError(f"Incomplete judge evidence for {judge}: {len(results)}/{len(key['packets'])} packets")
    return results


def run_codex(key: dict, path: Path, workers: int) -> None:
    brief = (HERE / "blind/brief.txt").read_bytes()
    if sha256_digest(brief) != key["briefSha256"]:
        raise ValueError("Wrong blind brief")
    existing = read_answers(path, "codex-sol", key, complete=False)
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = {}
        for name, settings in key["packets"].items():
            if name in existing:
                continue
            packet = (HERE / "blind" / name).read_bytes()
            if sha256_digest(packet) != settings["sha256"]:
                raise ValueError(f"Wrong blind packet: {name}")
            tasks[pool.submit(run_packet, key, name, brief, packet)] = name
        for future in as_completed(tasks):
            name = tasks[future]
            try:
                receipt = future.result()
            except (ValueError, KeyError, subprocess.TimeoutExpired) as error:
                failures.append(f"codex-sol {name}: {type(error).__name__} ({error})")
                continue
            with path.open("ab") as stream:
                stream.write(canonical_json_bytes(receipt))
            print(f"Sealed codex-sol {name}", flush=True)
    if failures:
        raise ValueError("\n".join(failures))
    receipts = read_answers(path, "codex-sol", key, complete=True)
    path.write_bytes(canonical_jsonl_bytes([receipts[name] for name in sorted(receipts)]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge", choices=JUDGES, default="codex-sol")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--batch-dir", type=Path)
    parser.add_argument("--blind-dir", type=Path)
    options = parser.parse_args()
    key = strict_json((HERE / "key.json").read_bytes())
    path = HERE / "answers" / f"{options.judge}.jsonl"
    if options.judge == "codex-sol":
        if options.batch_dir or options.blind_dir:
            parser.error("Batch and blind directories are only used for the Gemini import")
        run_codex(key, path, options.workers)
    else:
        if not options.batch_dir or not options.blind_dir:
            parser.error("The Gemini import requires --batch-dir and --blind-dir")
        existing = read_answers(path, options.judge, key, complete=False)
        preserved = [
            line
            for line in path.read_bytes().splitlines(keepends=True)
            if strict_json(line)["packet"].startswith("agency-")
        ]
        if len(preserved) != 10 or sum(name.startswith("agency-") for name in existing) != 10:
            raise ValueError("Missing preserved Gemini agency receipts")
        receipts = seal_gemini(key, options.batch_dir, options.blind_dir)
        path.write_bytes(b"".join(preserved) + canonical_jsonl_bytes(receipts))
        read_answers(path, options.judge, key, complete=True)
        print(f"Sealed {len(receipts)} Gemini hub packet receipts and preserved {len(preserved)} agency receipts")


if __name__ == "__main__":
    main()
