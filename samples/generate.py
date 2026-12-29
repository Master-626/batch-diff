"""Rebuild the two synthetic CSVs. The reference findings are maintained by hand."""

import argparse
import csv
import random
from pathlib import Path


def generate(seed: int, out: Path) -> None:
    frequency = random.Random(seed).randint(1, 999)
    baseline = [
        ("007", "voltage", "2.00", "V"),
        ("007", "current", "10", "mA"),
        ("008", "voltage", "0", "V"),
        ("009", "resistance", "1", "kohm"),
        ("010", "time", "1", "ms"),
        ("010", "time", "1", "ms"),
        ("011", "current", "1", "A"),
        ("012", "frequency", frequency, "kHz"),
    ]
    candidate = [
        ("012", "frequency", frequency * 1000, "Hz"),
        ("007", "voltage", "2100", "mV"),
        ("007", "current", "8", "mA"),
        ("008", "voltage", "50.1", "mV"),
        ("010", "time", "1", "ms"),
        ("010", "time", "2", "ms"),
        ("011", "current", "1", "V"),
        ("013", "resistance", "1", "Mohm"),
    ]
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("baseline.csv", baseline), ("candidate.csv", candidate)):
        with (out / name).open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("device_id", "test_item", "value", "unit"))
            writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    generate(args.seed, args.out)
