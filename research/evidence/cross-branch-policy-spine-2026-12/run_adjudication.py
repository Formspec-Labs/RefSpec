"""Run fresh blind packet sessions and retain model and packet provenance."""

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
    "gemini-pro": {
        "provider": "google",
        "model": "gemini-2.5-pro",
        "actor": "urn:ref:judge:google:gemini-2.5-pro",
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
GEMINI = (
    "gemini",
    "--skip-trust",
    "-m",
    JUDGES["gemini-pro"]["model"],
    "--approval-mode",
    "plan",
    "--extensions",
    "none",
    "--allowed-mcp-server-names",
    "none",
    "--output-format",
    "stream-json",
    "-p",
    "",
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


def fresh_session(judge: str, brief: bytes, packet: bytes) -> tuple[str, str]:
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
            if name
            in {
                "PATH",
                "HOME",
                "USER",
                "LOGNAME",
                "TERM",
                "LANG",
                "TMPDIR",
                "CODEX_HOME",
                "GEMINI_API_KEY",
                "GOOGLE_API_KEY",
                "GOOGLE_CLOUD_PROJECT",
                "GOOGLE_CLOUD_LOCATION",
                "GOOGLE_APPLICATION_CREDENTIALS",
                "GOOGLE_GENAI_USE_VERTEXAI",
                "GEMINI_DEFAULT_AUTH_TYPE",
            }
        }
        if judge == "gemini-pro":
            env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
        try:
            result = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", profile, *(CODEX if judge == "codex-sol" else GEMINI)],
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
        if b"UNSUPPORTED_CLIENT" in result.stderr:
            raise ValueError("Google rejected the Gemini CLI Code Assist sign-in (UNSUPPORTED_CLIENT)")
        raise ValueError(f"{judge} exited with status {result.returncode}")
    events = [strict_json(line) for line in result.stdout.splitlines() if line]
    if judge == "codex-sol":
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

    if any(event["type"] in {"tool_use", "tool_result", "error"} for event in events):
        raise ValueError("Gemini ran a tool or the session failed")
    # Requested-model labels are insufficient because Google routes this model ID
    # to a different backend. Require the provider's actual served-model field.
    served = {event["modelVersion"] for event in events if "modelVersion" in event}
    if served != {JUDGES[judge]["model"]}:
        raise ValueError("Gemini CLI did not attest the exact served gemini-2.5-pro model")
    if sum(event["type"] == "result" and event["status"] == "success" for event in events) != 1:
        raise ValueError("Gemini did not complete the turn")
    return "".join(
        event["content"] for event in events if event["type"] == "message" and event["role"] == "assistant"
    ), next(event["session_id"] for event in events if event["type"] == "init")


def run_packet(judge: str, name: str, brief: bytes, packet: bytes, expected: dict) -> dict:
    reply, session = fresh_session(judge, brief, packet)
    answer = strict_json(reply)
    validate_response(answer, expected)
    return {
        **JUDGES[judge],
        "packet": name,
        "packetSha256": sha256_digest(packet),
        "briefSha256": sha256_digest(brief),
        "responseSha256": sha256_digest(canonical_json_bytes(answer)),
        "session": session,
        "attestedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "answers": answer,
    }


def read_answers(path: Path, judge: str, key: dict, *, complete: bool) -> dict:
    results = {}
    sessions = set()
    if not path.exists():
        if complete:
            raise ValueError(f"Missing judge evidence: {judge}")
        return results
    for line in path.read_text(encoding="utf-8").splitlines():
        row = strict_json(line)
        name = row["packet"]
        if name not in key["packets"] or name in results or row["session"] in sessions or not row["session"]:
            raise ValueError(f"Unknown or repeated packet/session in {judge}: {name}")
        if any(row.get(field) != value for field, value in JUDGES[judge].items()):
            raise ValueError(f"Wrong judge identity for {judge}: {name}")
        if row["packetSha256"] != key["packets"][name]["sha256"] or row["briefSha256"] != key["briefSha256"]:
            raise ValueError(f"Judge evidence is for a different packet or brief: {name}")
        if row["responseSha256"] != sha256_digest(canonical_json_bytes(row["answers"])):
            raise ValueError(f"Corrupted response for {judge}: {name}")
        validate_response(row["answers"], expected_pairs(key["packets"][name]))
        sessions.add(row["session"])
        results[name] = row
    if complete and results.keys() != key["packets"].keys():
        raise ValueError(f"Incomplete judge evidence for {judge}: {len(results)}/{len(key['packets'])} packets")
    return results


def run(judge_names: list[str], workers: int) -> None:
    key = strict_json((HERE / "key.json").read_bytes())
    brief = (HERE / "blind/brief.txt").read_bytes()
    if sha256_digest(brief) != key["briefSha256"]:
        raise ValueError("Wrong blind brief")
    for judge in judge_names:
        if judge == "gemini-pro":
            # Probe the actual model before scheduling any live evidence packets.
            reply, _ = fresh_session(judge, b"Reply with only OK.", b"{}")
            if reply.strip() != "OK":
                raise ValueError("Gemini smoke check did not answer OK")
    answers = HERE / "answers"
    answers.mkdir(exist_ok=True)
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = {}
        for judge in judge_names:
            path = answers / f"{judge}.jsonl"
            existing = read_answers(path, judge, key, complete=False)
            for name, settings in key["packets"].items():
                if name in existing:
                    continue
                packet = (HERE / "blind" / name).read_bytes()
                if sha256_digest(packet) != settings["sha256"]:
                    raise ValueError(f"Wrong blind packet: {name}")
                future = pool.submit(run_packet, judge, name, brief, packet, expected_pairs(settings))
                tasks[future] = (judge, name, path)
        for future in as_completed(tasks):
            judge, name, path = tasks[future]
            try:
                receipt = future.result()
            except (ValueError, KeyError, TimeoutError, subprocess.TimeoutExpired) as error:
                failures.append(f"{judge} {name}: {type(error).__name__} ({error})")
                continue
            with path.open("ab") as stream:
                stream.write(canonical_json_bytes(receipt))
            print(f"Sealed {judge} {name}", flush=True)
    if failures:
        raise ValueError("\n".join(failures))
    for judge in judge_names:
        path = answers / f"{judge}.jsonl"
        receipts = read_answers(path, judge, key, complete=True)
        path.write_bytes(canonical_jsonl_bytes([receipts[name] for name in sorted(receipts)]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge", choices=JUDGES)
    parser.add_argument("--workers", type=int, default=4)
    options = parser.parse_args()
    run([options.judge] if options.judge else list(JUDGES), options.workers)


if __name__ == "__main__":
    main()
