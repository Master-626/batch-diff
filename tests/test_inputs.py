import csv
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from batch_diff.inputs import read_batch

HEADER = "device_id,test_item,value,unit\n"
ONE = HEADER + "A,voltage,1,V\n"


@pytest.mark.parametrize("entry", ["console", "module"])
def test_ac01_cli(entry, console_command, tmp_path):
    command = console_command if entry == "console" else [sys.executable, "-m", "batch_diff"]

    def run(*args):
        return subprocess.run(
            [*command, *args], check=False, capture_output=True, text=True, timeout=10
        )

    left = tmp_path / "one.csv"
    left.write_text(ONE, encoding="utf-8")
    right = tmp_path / "other.csv"
    out = tmp_path / "out"
    help_result = run("--help")
    assert help_result.returncode == 0
    assert "usage:" in help_result.stdout and "--force" in help_result.stdout
    assert not help_result.stderr
    assert list(tmp_path.iterdir()) == [left]

    for args, reason in [
        ([], "required"),
        ([left, right, "--out", out], "candidate other.csv"),
        ([right, left, "--out", out], "baseline other.csv"),
        ([left, left, "--out", out, "--unknown"], "--unknown"),
        ([left, left, "--out", out, "--for"], "--for"),
    ]:
        result = run(*args)
        assert result.returncode == 2
        assert result.stdout == "" and reason in result.stderr
        assert not out.exists()

    for name, text, expected, counts in [
        ("same", None, 0, "keys=1 ok=1 shift=0 blocked=0 findings=0\n"),
        ("shift", HEADER + "A,voltage,2,V", 1, "keys=1 ok=0 shift=1 blocked=0 findings=1\n"),
        ("block", HEADER, 1, "keys=1 ok=0 shift=0 blocked=1 findings=1\n"),
    ]:
        dest = tmp_path / name
        if text is not None:
            right.write_text(text, encoding="utf-8")
        result = run(left, left if text is None else right, "--out", dest)
        assert result.returncode == expected
        assert result.stdout == counts and result.stderr == ""
        assert {p.name for p in dest.iterdir()} == {"report.json", "report.md", "findings.csv"}


@pytest.mark.parametrize("end", ["\r\n", "\n", "\r"])
def test_ac02_csv(compare_csv, end):
    text = end.join(
        [
            '\ufeff" unit ", test_item ,note,device_id,value',
            ' V , voltage ,"embedded, ""quote""',
            'and line", 007 ," 1.00 "',
            "mA,current,unused,008,1",
        ]
    )
    report = compare_csv(text, HEADER, exit_code=1)
    assert report["inputs"]["baseline"] == {"file": "a.csv", "rows": 2, "extra_columns": ["note"]}
    first, second = report["findings"]
    assert [f["code"] for f in (first, second)] == ["missing_in_candidate"] * 2
    assert first["baseline"] == [
        {
            "file": "a.csv",
            "line": 2,
            "raw_device_id": " 007 ",
            "raw_test_item": " voltage ",
            "raw_unit": " V ",
            "raw_value": " 1.00 ",
            "unit_error": None,
            "normalized_value": "1",
        }
    ]
    assert second["baseline"][0]["line"] == 4
    assert "unused" not in json.dumps(report)


def test_ac02_csv_long_extra_and_literal_quotes(compare_csv):
    limit = csv.field_size_limit()
    text = HEADER.rstrip() + ',note\nD"7,voltage,1,V,' + "a" * 150000
    (finding,) = compare_csv(text, HEADER, exit_code=1)["findings"]
    assert finding["device_id"] == 'D"7'
    assert csv.field_size_limit() == limit


def test_ac02_csv_overlapping_readers(tmp_path, monkeypatch):
    small, large = tmp_path / "small.csv", tmp_path / "large.csv"
    small.write_text(ONE, encoding="utf-8")
    large.write_text(HEADER.rstrip() + ",note\nD,time,1,s," + "z" * 150000, encoding="utf-8")
    first_open, second_open = Event(), Event()
    original_open = Path.open

    def overlap(path, *args, **kwargs):
        if path == small:
            first_open.set()
            assert second_open.wait(5)
        elif path == large:
            second_open.set()
            assert first.result(timeout=5).rows == 1
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", overlap)
    original_limit = csv.field_size_limit(1024)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(read_batch, small, "baseline")
            assert first_open.wait(5)
            assert read_batch(large, "candidate").rows == 1
        assert csv.field_size_limit() == 1024
    finally:
        csv.field_size_limit(original_limit)


@pytest.mark.parametrize(
    ("bad", "location"),
    [
        ('D,voltage,"12"x,V', 'column 3 ("value")'),
        ('D,voltage,1,"V', 'column 4 ("unit")'),
        ('D"7,voltage,1,"V"x', 'column 4 ("unit")'),
        ('"one,""two\r\nthree",voltage,"12"x,V', 'column 3 ("value")'),
        ('"D"x,voltage,2,V', 'column 1 ("device_id")'),
        ('D,voltage,1,V,"extra', "column 5"),
    ],
)
def test_ac03_invalid_quoted_column(compare_csv, bad, location):
    text = HEADER + '"line\r\nbreak",voltage,1,V\r\n' + bad
    error = compare_csv(ONE, text, exit_code=2)
    assert f"candidate b.csv line 4 {location}:" in error


def test_ac03_invalid_quoted_header_and_reordered_columns(compare_csv):
    header = '\ufeff"unit"," note ",test_item,device_id,value'
    error = compare_csv(header + ',"bad"x\n', ONE, exit_code=2)
    assert "baseline a.csv line 1 column 6:" in error
    error = compare_csv(header + '\rV,"foo,bar"x,time,D,1', ONE, exit_code=2)
    assert 'baseline a.csv line 2 column 2 ("note"):' in error


@pytest.mark.parametrize(
    ("bad", "diagnostic"),
    [
        (b"", "missing header"),
        ("\ufeff", "missing header"),
        ("\ufeff\ufeff" + HEADER, "device_id"),
        ("device_id;test_item;value;unit\n", "device_id"),
        ("device_id,test_item,value\n", "unit"),
        (HEADER.rstrip() + ", value \n", "duplicate header 'value'"),
        (HEADER.rstrip() + ",note, note\n", "duplicate header 'note'"),
        (HEADER.rstrip() + ", \t \n", "empty header"),
        ('"device_id" ,test_item,value,unit\n', "expected after"),
    ],
)
def test_ac03_invalid_header(compare_csv, bad, diagnostic):
    error = compare_csv(bad, ONE, exit_code=2)
    assert "baseline a.csv line 1" in error and diagnostic in error


@pytest.mark.parametrize(
    ("bad", "diagnostic"),
    [
        ("\n", "got 0"),
        ("# comment\n", "got 1"),
        ("A,voltage,1\n", "got 3"),
        ("A,voltage,1,V,extra\n", "got 5"),
        ('"D\nA,voltage,1,V', "unexpected end"),
        ('"D"x,voltage,1,V', "expected after"),
        ('"D" ,voltage,1,V', "expected after"),
        ('" \t",voltage,1,V', r"empty device_id ' \t'"),
        ("D,Voltage,1,V", "unknown test_item 'Voltage'"),
        ('D,"bad\nitem",1,V', r"unknown test_item 'bad\nitem'"),
    ],
)
def test_ac03_invalid_after_anomaly(compare_csv, bad, diagnostic):
    # The malformed row follows a multiline unit conflict.
    error = compare_csv(ONE, HEADER + '"D\n2",voltage,2,A\n' + bad, exit_code=2)
    assert "candidate b.csv line 4" in error and diagnostic in error


@pytest.mark.parametrize("payload", [b"\xff", b"\xef\xbb", b"\xc3(", b"\xed\xa0\x80"])
def test_ac03_invalid_utf8(compare_csv, payload):
    prefix = (HEADER.rstrip() + ",note\nA,voltage,1,V," + "é" * 10000).encode()
    error = compare_csv(ONE, prefix + payload, exit_code=2)
    assert "candidate b.csv" in error
    assert f"invalid UTF-8 at byte offset {len(prefix)}" in error


def test_ac03_invalid_empty_comparison(compare_csv):
    error = compare_csv(HEADER, HEADER, exit_code=2)
    assert "no data rows" in error and "a.csv" in error and "b.csv" in error


def test_ac04_keys(compare_csv):
    a = (
        HEADER.rstrip()
        + ", note ,x\n"
        + (
            " 007 ,voltage,2,V,same,x\n"
            "007,current,1,A,red,x\n"
            "7,voltage,3,V,x,x\n"
            "D,voltage,4,V,x,x\n"
            "d,voltage,5,V,x,x\n"
            "\u00a0D,voltage,6,V,x,x\n"
            "é,voltage,7,V,x,x\n"
            "e\u0301,voltage,8,V,x,x\n"
        )
    )
    b = (
        "value,unit,device_id,note,test_item\n"
        "8,V,e\u0301,,voltage\n"
        "5,V,d,y,voltage\n"
        "3,V,7,y,voltage\n"
        "7,V,é,,voltage\n"
        "1,A,007,blue,current\n"
        "6,V,\u00a0D,,voltage\n"
        '2,V,007,"different, optional",voltage\n'
        "4,V,D,,voltage"
    )
    report = compare_csv(a, b, exit_code=0)
    assert report["summary"]["keys"] == report["summary"]["ok"] == 8
    assert report["summary"]["ok_changed"] == 0
    assert report["inputs"]["baseline"]["extra_columns"] == ["note", "x"]
    assert not report["findings"]


@pytest.mark.parametrize("missing", ["baseline", "candidate"])
def test_ac04_keys_missing(compare_csv, missing):
    a, b = (HEADER, ONE) if missing == "baseline" else (ONE, HEADER)
    other, filename = ("candidate", "b.csv") if missing == "baseline" else ("baseline", "a.csv")
    (finding,) = compare_csv(a, b, exit_code=1)["findings"]
    assert finding["code"] == f"missing_in_{missing}"
    assert finding[missing] == []
    assert finding[other] == [
        {
            "file": filename,
            "line": 2,
            "raw_device_id": "A",
            "raw_test_item": "voltage",
            "raw_value": "1",
            "raw_unit": "V",
            "normalized_value": "1",
            "unit_error": None,
        }
    ]
