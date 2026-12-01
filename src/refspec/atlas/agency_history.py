"""Look up reviewed, function-specific facts for a historical Federal Register agency."""

import argparse
import hashlib
import json
from datetime import date
from importlib.resources import files
from typing import Any

_FACTS = "resources/agency_history/2026-11-30.json"
_DIGEST = "b7e5ab314434b2eb1f8443ed1b623cf875c0b5db088b03f449f1de6d6fced028"


def agency_history(agency: int, *, as_of: date = date.max) -> list[dict[str, Any]]:
    """Return the dated facts reviewed for this agency, including their source locators."""
    payload = files("refspec").joinpath(_FACTS).read_bytes()
    if hashlib.sha256(payload).hexdigest() != _DIGEST:
        raise ValueError("agency history differs from the reviewed decisions")
    return [
        fact for fact in json.loads(payload)["facts"]
        if fact["agency"] == agency and fact["effective"] <= as_of.isoformat()
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agency", type=int, help="Federal Register agency ID")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.max, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    print(json.dumps(agency_history(args.agency, as_of=args.as_of), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
