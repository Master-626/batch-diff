"""Run verified Linux CLI measurements and print a Markdown record to stdout."""

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path


def generate(folder: Path, rows: int, seed: int) -> tuple[Path, Path]:
    rng = random.Random(seed)
    a, b = folder / "baseline.csv", folder / "candidate.csv"
    with (
        a.open("x", encoding="utf-8", newline="") as left,
        b.open("x", encoding="utf-8", newline="") as right,
    ):
        for stream in (left, right):
            stream.write("device_id,test_item,value,unit\n")
        for i in range(1, rows + 1):
            value = rng.randint(1, 9)
            candidate = value + (i % 1000 == 0)
            left.write(f"D{i},voltage,{value},V\n")
            right.write(f"D{i},voltage,{candidate * 1000},mV\n")
    return a, b


def verify(out: Path, rows: int, status: int) -> dict:
    shifts = rows // 1000
    if status != int(shifts > 0):
        raise RuntimeError(f"unexpected CLI exit {status}")
    if {p.name for p in out.iterdir()} != {"report.json", "report.md", "findings.csv"}:
        raise RuntimeError("incomplete report set")
    report = json.loads((out / "report.json").read_bytes())
    counts = report["summary"]
    expected = {
        "keys": rows,
        "ok": rows - shifts,
        "ok_changed": 0,
        "shift": shifts,
        "blocked": 0,
        "findings": shifts,
    }
    if any(report["inputs"][side]["rows"] != rows for side in ("baseline", "candidate")):
        raise RuntimeError("unexpected input row count")
    if any(counts[key] != value for key, value in expected.items()):
        raise RuntimeError(f"unexpected summary {counts}")
    codes = counts["by_code"]
    if codes["value_shift"] != shifts or sum(codes.values()) != shifts:
        raise RuntimeError(f"unexpected finding counts {codes}")
    ids = {f["device_id"] for f in report["findings"] if f["code"] == "value_shift"}
    if len(report["findings"]) != shifts or ids != {f"D{i}" for i in range(1000, rows + 1, 1000)}:
        raise RuntimeError("unexpected shift locations")
    return counts


def measure(rows: int, seed: int) -> str:
    with tempfile.TemporaryDirectory(prefix="batch-diff-bench-") as temporary:
        folder = Path(temporary)
        a, b = generate(folder, rows, seed)
        out = folder / "reports"
        command = [sys.executable, "-m", "batch_diff", a, b, "--out", out]
        with (folder / "cli.log").open("wb") as log:
            start = time.monotonic_ns()
            with subprocess.Popen(command, stdout=log, stderr=log) as child:
                _, status, usage = os.wait4(child.pid, 0)
                elapsed_ns = time.monotonic_ns() - start
                # wait4 has already reaped this specific child.
                child.returncode = os.waitstatus_to_exitcode(status)
        counts = verify(out, rows, child.returncode)
        seconds = elapsed_ns / 1_000_000_000
        kib = usage.ru_maxrss
        if seconds <= 0 or kib <= 0:
            raise RuntimeError("missing wall time or peak RSS")
        return (
            f"| {rows} | {seconds:.9f} | {kib} | {kib / 1024:.3f} | {2 * rows / seconds:.2f} "
            f"| {counts['ok']} | {counts['shift']} | {counts['blocked']} "
            f"| {counts['findings']} | {child.returncode} |"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[100000, 1000000])
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or min(args.rows) < 1:
        parser.error("requires Linux and positive row counts")

    print("# batch-diff benchmark\n")
    print(
        f"`python3 benchmarks/bench.py --rows {' '.join(map(str, args.rows))} --seed {args.seed}`\n"
    )
    print(
        f"{date.today()} · Python {platform.python_version()} · {os.cpu_count()} logical CPUs · Linux\n"
    )
    print("Wall time runs from launch of a fresh CLI process through exit, including both reads,")
    print("comparison with default rules and all three report writes. Generation, verification and")
    print(
        "cleanup are excluded. Peak RSS comes from wait4 for each child. Throughput counts both files.\n"
    )
    print(
        "| Rows per file | Wall (s) | Peak RSS (KiB) | Peak RSS (MiB) | Input rows/s | OK | Shift | Blocked | Findings | Exit |"
    )
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    failed = False
    for rows in args.rows:
        try:
            print(measure(rows, args.seed), flush=True)
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            failed = True
            print(f"| {rows} | Incomplete |", flush=True)
            print(f"Benchmark failed for {rows} rows: {exc}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
