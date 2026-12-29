"""Command-line entry point for batch-diff."""

import argparse
import sys
from pathlib import Path

from .core import compare
from .inputs import BatchDiffError
from .reports import write_reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="batch-diff",
        description="Compare device measurements by device ID and test item.",
        epilog="Exit 0 for all OK, 1 for shifts or blocked keys, 2 for errors.",
        allow_abbrev=False,
    )
    parser.add_argument("baseline", metavar="BASELINE.csv", type=Path)
    parser.add_argument("candidate", metavar="CANDIDATE.csv", type=Path)
    parser.add_argument(
        "--out", type=Path, required=True, metavar="DIR", help="new report directory"
    )
    parser.add_argument("--rules", type=Path, metavar="FILE.json", help="complete tolerance rules")
    parser.add_argument(
        "--force", action="store_true", help="replace only a dedicated report directory"
    )
    args = parser.parse_args(argv)
    inputs = [args.baseline, args.candidate]
    if args.rules is not None:
        inputs.append(args.rules)
    try:
        report = compare(args.baseline, args.candidate, args.rules)
        write_reports(report, args.out, force=args.force, inputs=inputs)
    except (BatchDiffError, OSError, UnicodeError) as exc:
        print(f"batch-diff: {exc}", file=sys.stderr)
        return 2

    summary = report["summary"]
    print(
        " ".join(f"{key}={summary[key]}" for key in ("keys", "ok", "shift", "blocked", "findings"))
    )
    return 1 if summary["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
