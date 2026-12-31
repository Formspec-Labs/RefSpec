"""Look up reviewed, function-specific facts for a historical Federal Register agency."""

import argparse
import hashlib
import json
from datetime import date
from importlib.resources import files
from typing import Any

# Each reviewed file is append-only and pinned by its own digest; a later review adds a file, never edits one.
# 2026-12-05 adds the kind ``termination`` (REF-084): an agency that ended with no successor.
HISTORY_FILES = (
    ("resources/agency_history/2026-11-30.json", "b7e5ab314434b2eb1f8443ed1b623cf875c0b5db088b03f449f1de6d6fced028"),
    ("resources/agency_history/2026-12-05.json", "543b552a66862b0c22877495640fd9fe6538b54f698a10826c2132749267c902"),
    ("resources/agency_history/2026-12-31.json", "23c5e825624a2df64248966c9c5e470c796906ede8dd8675d3fc323593b5d5c8"),
)


def reviewed_facts() -> list[dict[str, Any]]:
    """Verify all reviewed files before returning facts for any agency."""
    facts = []
    for path, digest in HISTORY_FILES:
        payload = files("refspec").joinpath(path).read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError("agency history differs from the reviewed decisions")
        facts.extend(json.loads(payload)["facts"])
    return facts


def agency_history(agency: int, *, as_of: date = date.max) -> list[dict[str, Any]]:
    """Return the dated facts reviewed for this agency, including their source locators."""
    return [fact for fact in reviewed_facts() if fact["agency"] == agency and fact["effective"] <= as_of.isoformat()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agency", type=int, help="Federal Register agency ID")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.max, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    print(json.dumps(agency_history(args.agency, as_of=args.as_of), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
