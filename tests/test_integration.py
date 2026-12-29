"""Benchmark verification and Python reference cases for the Stage 4 browser tests."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

CASES = json.loads(Path("tests/parity/cases.json").read_bytes())


def verify_measurements(markdown, sizes):
    data = [line.strip("|").split("|") for line in markdown.splitlines() if line.startswith("| ")]
    assert len(data) == 2 + len(sizes)
    for size, row in zip(sizes, data[2:]):
        count, elapsed, kib, mib, rate, ok, shifts, blocked, findings, status = map(str.strip, row)
        assert int(count) == size
        assert float(elapsed) > 0 and int(kib) > 0
        assert mib == f"{int(kib) / 1024:.3f}"
        assert rate == f"{2 * size / float(elapsed):.2f}"
        assert int(ok) == size - size // 1000 and int(shifts) == size // 1000
        assert blocked == "0" and findings == shifts and int(status) == int(size >= 1000)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux wait4 RSS units")
def test_ac13_benchmark_smoke():
    result = subprocess.run(
        [sys.executable, "benchmarks/bench.py", "--rows", "999", "1000", "--seed", "42"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert not result.stderr
    verify_measurements(result.stdout, [999, 1000])


def test_ac13_benchmark_record():
    record = Path("benchmarks/benchmark.md").read_text(encoding="utf-8")
    assert "python3 benchmarks/bench.py --rows 100000 1000000 --seed 42" in record
    verify_measurements(record, [100000, 1000000])


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_ac14_parity_python_reference(compare_csv, case):
    result = compare_csv(
        case["baseline"], case["candidate"], rules=case.get("rules"), exit_code=case["exit"]
    )
    if case["exit"] == 2:
        assert "batch-diff:" in result
    else:
        assert [finding["code"] for finding in result["findings"]] == case["codes"]
        assert result["inputs"]["baseline"]["file"] == "a.csv"
        assert result["inputs"]["candidate"]["file"] == "b.csv"


def test_ac15_demo_reference_data(compare_csv):
    # Verify the source data needed for the demo's filter, detail and edited rules.
    a, b = Path("samples/baseline.csv"), Path("samples/candidate.csv")
    report = compare_csv(a, b, exit_code=1)
    reference = json.loads(Path("samples/expected.json").read_bytes())
    assert report["summary"] == reference["summary"]
    assert report["findings"] == reference["findings"]
    shifts = [f["device_id"] for f in report["findings"] if f["code"] == "value_shift"]
    assert shifts[::-1] == ["008", "007"]
    duplicate = next(f for f in report["findings"] if f["device_id"] == "010")
    for side in ("baseline", "candidate"):
        assert [source["line"] for source in duplicate[side]] == [6, 7]
    rules = json.loads(Path("samples/rules.json").read_bytes())
    rules["rel_tol"] = "0"
    edited = compare_csv(a, b, rules=rules, exit_code=1)
    assert edited["summary"]["shift"] == 3
    assert edited["summary"]["blocked"] == report["summary"]["blocked"]
