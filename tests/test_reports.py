import csv
import json
import os
import stat
import subprocess
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import DEFAULT, patch

import pytest

from batch_diff import compare
from batch_diff import reports as renderers

HEADER = "device_id,test_item,value,unit\n"
CSV_FIELDS = (
    "device_id,test_item,status,code,severity,canonical_unit,delta,threshold,baseline,candidate"
)
FILES = {"report.json", "findings.csv", "report.md"}
SAMPLES = Path("samples")


def contents(directory):
    return {p.name: p.read_bytes() for p in directory.iterdir()}


def check_schema(report):
    assert set(report) == {"schema_version", "inputs", "rules", "summary", "findings"}
    assert report["schema_version"] == "1"
    assert report["rules"] == json.loads((SAMPLES / "rules.json").read_bytes())
    assert set(report["inputs"]) == {"baseline", "candidate"}
    summary = report["summary"]
    findings = report["findings"]
    assert set(summary) == {"keys", "ok", "ok_changed", "shift", "blocked", "findings", "by_code"}
    counts = summary["by_code"]
    assert set(counts) == {
        "missing_in_baseline",
        "missing_in_candidate",
        "duplicate_in_baseline",
        "duplicate_in_candidate",
        "unit_conflict",
        "value_shift",
    }
    for key, count in summary.items():
        if key != "by_code":
            assert type(count) is int and count >= 0
    assert all(type(value) is int and value >= 0 for value in counts.values())
    assert summary["keys"] == summary["ok"] + summary["shift"] + summary["blocked"]
    assert summary["ok_changed"] <= summary["ok"]
    assert summary["findings"] == len(findings) == sum(counts.values())
    assert Counter(counts) == Counter(f["code"] for f in findings)
    for finding in findings:
        assert set(finding) == set(CSV_FIELDS.split(","))
        for side in ("baseline", "candidate"):
            for source in finding[side]:
                assert set(source) == {
                    "file",
                    "line",
                    "raw_device_id",
                    "raw_test_item",
                    "raw_value",
                    "raw_unit",
                    "normalized_value",
                    "unit_error",
                }
                assert source["file"] == report["inputs"][side]["file"]
                assert type(source["line"]) is int and source["line"] > 0


def test_ac10_reports_reproducible_and_inert(tmp_path, cli):
    special = '设备|`<script>alert("x")</script>,\r\nnext'
    rows = [
        ("\U00010000", "voltage", 1, "V"),
        ("\ue000", "voltage", 1, "V"),
        ("D2", "voltage", 1, "V"),
        ("D10", "voltage", 1, "V"),
        ("D10", "current", 4, "mA"),
        ("D", "time", 0, "us"),
        ("E\rF", "time", 1, "ms"),
        (special, "voltage", " 01.0 ", "mV"),
        ("Ω", "voltage", 1, "MV"),
    ]
    runs = []
    for folder in ("first", "second"):
        root = tmp_path / folder
        a, b = [root / side / "batch.csv" for side in ("left", "right")]
        for path in (a, b):
            path.parent.mkdir(parents=True)
        with a.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER.strip().split(","))
            writer.writerows(rows)
        b.write_bytes((HEADER + "D10,voltage,2000,mV\nD2,voltage,1,A\n").encode())
        out = root / "result"
        cli(a, b, "--out", out, exit_code=1)
        runs.append(contents(out))
        assert json.loads(runs[-1]["report.json"]) == compare(a, b)

    assert runs[0] == runs[1]
    for data in runs[0].values():
        assert data.endswith(b"\n") and not data.endswith(b"\r\n")
        assert not data.startswith(b"\xef\xbb\xbf")
        assert str(tmp_path).encode() not in data
        assert "设备".encode() in data
    report = json.loads(runs[0]["report.json"])
    assert (
        runs[0]["report.json"]
        == (
            json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
    )
    check_schema(report)
    assert report["inputs"] == {
        "baseline": {"file": "batch.csv", "rows": len(rows), "extra_columns": []},
        "candidate": {"file": "batch.csv", "rows": 2, "extra_columns": []},
    }
    findings = report["findings"]
    assert [(f["device_id"], f["test_item"]) for f in findings] == [
        ("D", "time"),
        ("D10", "current"),
        ("D10", "voltage"),
        ("D2", "voltage"),
        ("E\rF", "time"),
        ("Ω", "voltage"),
        ("Ω", "voltage"),
        (special, "voltage"),
        ("\ue000", "voltage"),
        ("\U00010000", "voltage"),
    ]
    assert [f["code"] for f in findings[5:7]] == ["missing_in_candidate", "unit_conflict"]
    assert findings[5]["baseline"][0]["line"] == 12
    assert findings[7]["baseline"][0]["raw_device_id"] == special
    assert b'"E\rF",time' in runs[0]["findings.csv"]
    with (out / "findings.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        assert reader.fieldnames == CSV_FIELDS.split(",")
        decoded = list(reader)
    for row in decoded:
        for side in ("baseline", "candidate"):
            row[side] = json.loads(row[side])
        for number in ("delta", "threshold"):
            row[number] = row[number] or None
    assert decoded == findings

    md = runs[0]["report.md"].decode()
    assert "<script>" not in md and "|" not in md
    assert r"设备\u007c\u0060\u003cscript\u003e" in md and r"\r\nnext" in md
    assert 'Baseline `"batch.csv"` (9 rows)' in md and 'Candidate `"batch.csv"` (2 rows)' in md
    assert 'value `" 01.0 "`, unit `"mV"`, normalized 0.001 V' in md
    assert "line 12" in md and "normalized 0 s" in md and "normalized unavailable" in md
    assert "unit error incompatible" in md and "Candidate missing" in md
    assert "Delta 1 V, threshold 0.05 V" in md and "Delta and threshold unavailable" in md
    assert json.loads(md.split("~~~json\n")[1].split("~~~")[0]) == report["rules"]
    for code, count in report["summary"]["by_code"].items():
        assert f"{code} = {count}" in md
    sections = md.split("\n### ")[2:]
    assert len(sections) == len(findings)
    for section, finding in zip(sections, findings):
        assert finding["code"] in section and finding["status"] in section
        for side in ("baseline", "candidate"):
            for source in finding[side]:
                assert f'{side.title()} `"batch.csv"` line {source["line"]}' in section


def test_ac10_reports_clean(tmp_path, cli):
    a = SAMPLES / "candidate.csv"
    clean = tmp_path / "clean.csv"
    clean.write_text(HEADER + "007,voltage,1,V\n", encoding="utf-8")
    out = tmp_path / "result"
    cli(clean, clean, "--out", out, exit_code=0)
    files = contents(out)
    report = json.loads(files["report.json"])
    check_schema(report)
    assert report["findings"] == []
    assert files["findings.csv"] == (CSV_FIELDS + "\n").encode()
    assert b"No findings." in files["report.md"]
    # Same input on both sides still gets checked independently.
    cli(a, a, "--out", out, "--force", exit_code=1)
    assert [f["code"] for f in json.loads((out / "report.json").read_bytes())["findings"]] == [
        "duplicate_in_baseline",
        "duplicate_in_candidate",
        "unit_conflict",
    ]


def test_ac10_reports_embedded_nul(tmp_path, cli):
    a, b, out = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "out"
    a.write_bytes(b"device_id,test_item,value,unit,n\0ote\nD\0A,time,1,m\0s,ignored\n")
    b.write_bytes((HEADER + "D\0A,time,1,s\n").encode())
    cli(a, b, "--out", out, exit_code=1)
    files = contents(out)
    report = json.loads(files["report.json"])
    assert report["inputs"]["baseline"]["extra_columns"] == ["n\0ote"]
    (finding,) = report["findings"]
    assert finding["device_id"] == "D\0A" and finding["code"] == "unit_conflict"
    assert finding["baseline"][0]["raw_unit"] == "m\0s"
    assert b"D\0A,time," in files["findings.csv"]
    assert b"D\\u0000A" in files["report.md"]


@pytest.fixture
def local_inputs(tmp_path):
    sources = []
    for name in ("baseline.csv", "candidate.csv", "rules.json"):
        file = tmp_path / name
        file.write_bytes((SAMPLES / name).read_bytes())
        sources.append(file)
    yield sources
    for file in sources:
        assert file.read_bytes() == (SAMPLES / file.name).read_bytes()


def test_ac11_output_existing(tmp_path, local_inputs, cli):
    a, b, _ = local_inputs
    out = tmp_path / "out"
    out.mkdir()
    cli(a, b, "--out", out, exit_code=2)
    assert contents(out) == {}
    cli(a, b, "--out", out, "--force", exit_code=1)
    previous = contents(out)
    assert set(previous) == FILES
    cli(b, a, "--out", out, exit_code=2)
    assert contents(out) == previous
    cli(b, a, "--out", out, "--force", exit_code=1)
    assert set(contents(out)) == FILES and contents(out) != previous
    fresh = tmp_path / "fresh"
    cli(a, b, "--out", fresh, "--force", exit_code=1)
    assert contents(fresh) == previous
    (fresh / "report.md").unlink()
    cli(a, b, "--out", fresh, "--force", exit_code=1)
    assert contents(fresh) == previous


@pytest.mark.parametrize(
    "kind",
    [
        "absent-parent",
        "file",
        "symlink-dir",
        "broken-link",
        "symlink-report",
        "unrelated",
        "directory-report",
        "hardlink-a",
        "hardlink-b",
        "hardlink-rules",
        "direct-input",
    ],
)
def test_ac11_output_refuse(tmp_path, local_inputs, cli, kind):
    a, b, rules = local_inputs
    out = tmp_path / "out"
    if kind == "absent-parent":
        out = tmp_path / "missing" / "out"
    elif kind == "file":
        out.write_bytes(b"old")
    elif kind == "symlink-dir":
        real = tmp_path / "real"
        real.mkdir()
        out.symlink_to(real, target_is_directory=True)
    elif kind == "broken-link":
        out.symlink_to(tmp_path / "missing")
    else:
        out.mkdir()
        target = out / "report.json"
        if kind == "symlink-report":
            target.symlink_to(a)
        elif kind == "directory-report":
            target.mkdir()
        elif kind == "unrelated":
            target.write_bytes(b"previous")
            (out / "keep").write_bytes(b"untouched")
        elif kind == "direct-input":
            target.write_bytes(a.read_bytes())
            a = target
        else:
            target.hardlink_to({"hardlink-a": a, "hardlink-b": b, "hardlink-rules": rules}[kind])

    def snapshot():
        return {
            path: (path.lstat().st_ino, path.read_bytes() if path.is_file() else None)
            for path in tmp_path.rglob("*")
        }

    before = snapshot()
    cli(a, b, "--rules", rules, "--out", out, "--force", exit_code=2)
    assert snapshot() == before


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("step", ["write", "replace"])
def test_ac11_output_rollback(tmp_path, cli, local_inputs, monkeypatch, prior, step):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    if prior:
        cli(b, a, "--out", out, exit_code=1)
        old = contents(out)
    before = set(tmp_path.iterdir())

    def fail_write(report, stream):
        stream.write("partial")
        raise OSError("injected write error")

    def fail_replace(source, destination):
        raise OSError("injected replacement error")

    if step == "write":
        monkeypatch.setattr(renderers, "_write_csv", fail_write)
    else:
        monkeypatch.setattr(os, "replace", fail_replace)
    assert "injected" in cli(a, b, "--out", out, "--force", exit_code=2)
    assert set(tmp_path.iterdir()) == before
    if prior:
        assert contents(out) == old
    else:
        assert not out.exists()


@pytest.mark.parametrize("empty", [False, True])
def test_ac11_output_restore_failure_keeps_backup(tmp_path, local_inputs, cli, monkeypatch, empty):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    if empty:
        out.mkdir()
    else:
        cli(a, a, "--out", out, exit_code=1)
    previous = contents(out)
    rename = Path.rename

    def fail_restore(source, target):
        if source.name == "old":
            raise OSError("restore failed")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail_restore)
    with patch("os.replace", side_effect=OSError("publish failed")):
        error = cli(a, b, "--out", out, "--force", exit_code=2)
    (saved,) = tmp_path.glob(".batch-diff-*/old")
    assert contents(saved) == previous
    assert "publish failed" in error and "restore failed" in error
    assert str(saved) in error and str(out) in error


@pytest.mark.parametrize("prior", [False, True])
def test_ac11_output_cleanup_failure_after_publish(tmp_path, local_inputs, cli, monkeypatch, prior):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    if prior:
        cli(a, a, "--out", out, exit_code=1)
    control = tmp_path / "control"
    expected = cli(a, b, "--out", control, exit_code=1)
    rmdir = Path.rmdir
    failures = []

    def fail_cleanup(path):
        if path.name.startswith(".batch-diff-"):
            failures.append(path)
            raise OSError("injected cleanup failure")
        rmdir(path)

    monkeypatch.setattr(Path, "rmdir", fail_cleanup)
    assert cli(a, b, "--out", out, "--force", exit_code=1) == expected
    assert failures and contents(out) == contents(control)


@pytest.mark.parametrize("relative", [True, False])
def test_ac11_output_current_directory(tmp_path, local_inputs, cli, monkeypatch, relative):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    out.mkdir()
    before = out.stat()
    with monkeypatch.context() as context:
        context.chdir(out)
        dest = "." if relative else out
        cli(a, b, "--out", dest, "--force", exit_code=1)
        assert os.path.samestat(before, out.stat()) and Path.cwd() == out
        assert set(contents(Path("."))) == FILES
        cli(b, a, "--out", dest, "--force", exit_code=1)
        assert json.loads(Path("report.json").read_bytes()) == compare(b, a)
        assert os.path.samestat(before, out.stat())


def test_ac11_output_current_directory_rollback(tmp_path, local_inputs, cli, monkeypatch):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    out.mkdir()
    (out / "findings.csv").write_bytes(b"previous")
    (out / "report.md").write_bytes(b"previous")
    previous = contents(out)
    with (
        monkeypatch.context() as context,
        patch("os.replace", wraps=os.replace, side_effect=[DEFAULT, DEFAULT, OSError("third")]),
    ):
        context.chdir(out)
        assert "third" in cli(a, b, "--out", ".", "--force", exit_code=2)
        assert contents(Path(".")) == previous
    assert not list(tmp_path.glob(".batch-diff-*"))


def test_ac11_output_parent_via_symlink(tmp_path, local_inputs, cli):
    a, b, _ = local_inputs
    via, real = tmp_path / "via", tmp_path / "real"
    via.mkdir()
    (real / "sub").mkdir(parents=True)
    link = via / "link"
    link.symlink_to(real / "sub", target_is_directory=True)
    cli(a, b, "--out", link / ".." / "result", exit_code=1)
    assert {p.name for p in real.iterdir()} == {"sub", "result"}
    assert set(contents(real / "result")) == FILES
    assert list(via.iterdir()) == [link]
    cli(a, b, "--out", link, "--force", exit_code=2)
    assert contents(real / "sub") == {}


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_ac11_output_preserves_private_modes(tmp_path, local_inputs, cli):
    a, b, _ = local_inputs
    out = tmp_path / "reports"
    out.mkdir(mode=0o700)
    old = out / "report.json"
    old.write_bytes(b"private")
    old.chmod(0o600)
    cli(a, b, "--out", out, "--force", exit_code=1)
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    assert stat.S_IMODE(old.stat().st_mode) == 0o600


def test_ac12_sample(tmp_path, console_command):
    regenerated = tmp_path / "generated"
    subprocess.run(
        [sys.executable, "samples/generate.py", "--seed", "42", "--out", regenerated],
        check=True,
        timeout=10,
    )
    assert contents(regenerated) == {
        name: (SAMPLES / name).read_bytes() for name in ("baseline.csv", "candidate.csv")
    }
    out = tmp_path / "report"
    result = subprocess.run(
        [
            *console_command,
            "samples/baseline.csv",
            "samples/candidate.csv",
            "--rules",
            "samples/rules.json",
            "--out",
            out,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1 and not result.stderr
    assert result.stdout == "keys=8 ok=2 shift=2 blocked=4 findings=7\n"
    report = json.loads((out / "report.json").read_bytes())
    check_schema(report)
    expected = json.loads((SAMPLES / "expected.json").read_bytes())
    assert {key: report[key] for key in ("summary", "findings")} == expected
    for side, lines in [
        ("baseline", [[3], [4], [5], [6, 7], [6, 7], [8], []]),
        ("candidate", [[4], [5], [], [6, 7], [6, 7], [8], [9]]),
    ]:
        assert [[s["line"] for s in f[side]] for f in report["findings"]] == lines
