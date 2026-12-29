"""Build the two Census rosters offline and verify their EAVS key sets."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from refspec.civic.counties_roster import build_rosters

# SHA-256 of the sorted, concatenated fixed-width keys in the two EAVS Parquet dimensions.
EAVS_PINS = {
    "dim_state": (56, "e020dfbbd24e032c19aacc9724ab64930d57b8c1326c8fe21b1756ba243589ed"),
    "dim_county_2022": (3235, "c9d7b7fe2db724edf0d54c5d2807b125fbb835f3a3bc140acf544bfe64622034"),
}


def check_parity(rosters: dict) -> None:
    keys = {
        "dim_state": [row["state_fips"] for row in rosters["us-states"] if row["in_eavs_56"]],
        "dim_county_2022": [row["county_fips"] for row in rosters["us-counties"]],
    }
    for name, codes in keys.items():
        digest = sha256("".join(sorted(codes)).encode("ascii")).hexdigest()
        if (len(codes), digest) != EAVS_PINS[name]:
            raise ValueError(f"EAVS {name} key set differs: {len(codes)} rows, SHA-256 {digest}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Verify all inputs and key sets without writing files.")
    mode.add_argument("--output", type=Path, help="Write both verified rosters to a new JSON file.")
    args = parser.parse_args()
    rosters = build_rosters()
    check_parity(rosters)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(rosters, stream, ensure_ascii=False)
            stream.write("\n")
    print("Verified 60 state codes (56 EAVS) and 3,235 county codes (3,144 states/DC, 91 territories).")
    print("Both key sets match the pinned EAVS dimensions.")


if __name__ == "__main__":
    main()
