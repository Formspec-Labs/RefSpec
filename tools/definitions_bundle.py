"""Build the shared ODCS definitions or check local copies using only the standard library."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

NAME = "definitions-bundle.v1.json"
MAX_BYTES = 200_000


def build(output: Path) -> None:
    from refspec.release_model import canonical_json_bytes
    from refspec.spicyentities import EXPECTED_DEFINITION_NAMES, load_all_definitions

    definitions = load_all_definitions()
    if tuple(definitions) != EXPECTED_DEFINITION_NAMES:
        raise ValueError("Shared definition inventory changed")
    data = canonical_json_bytes({"schemaVersion": 1, "definitions": definitions})
    if len(data) >= MAX_BYTES:
        raise ValueError(f"{NAME} must stay below {MAX_BYTES} bytes")
    output.mkdir(parents=True, exist_ok=True)
    (output / NAME).write_bytes(data)
    (output / f"{NAME}.sha256").write_bytes(f"{sha256(data).hexdigest()}  {NAME}\n".encode())


def check(bundle: Path, digest: str, local: list[Path]) -> None:
    data = bundle.read_bytes()
    if sha256(data).hexdigest() != digest.lower():
        raise ValueError(f"{bundle} differs from the pinned SHA-256")
    doc = json.loads(data)
    if not isinstance(doc, dict) or "schemaVersion" not in doc:
        raise ValueError("Definitions bundle is missing schemaVersion")
    if type(doc["schemaVersion"]) is not int or doc["schemaVersion"] != 1:
        raise ValueError("Unsupported definitions bundle version")
    definitions = doc.get("definitions")
    if not isinstance(definitions, dict):
        raise ValueError("Definitions bundle is missing definitions object")
    for path in local:
        if path.stem not in definitions or json.loads(path.read_bytes()) != definitions[path.stem]:
            raise ValueError(f"{path} does not match the pinned RefSpec definition")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("output", type=Path)
    verify = commands.add_parser("check")
    verify.add_argument("bundle", type=Path)
    verify.add_argument("--sha256", required=True)
    verify.add_argument("definitions", type=Path, nargs="+", help="Local <definition-name>.json files")
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args.output)
        else:
            check(args.bundle, args.sha256, args.definitions)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
