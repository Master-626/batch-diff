import json
from decimal import Inexact, localcontext
from pathlib import Path

import pytest

from batch_diff import BatchDiffError, compare

HEADER = "device_id,test_item,value,unit\n"
RULES = Path("samples/rules.json")


def voltage(value):
    return HEADER + f"D,voltage,{value},V\n"


def test_ac05_blockers_independent(compare_csv):
    a = voltage("1") + "D,voltage,1,V\nD,voltage,2,A\n"
    report = compare_csv(a, HEADER, exit_code=1)
    assert report["summary"]["keys"] == report["summary"]["blocked"] == 1
    findings = report["findings"]
    assert [f["code"] for f in findings] == [
        "missing_in_candidate",
        "duplicate_in_baseline",
        "unit_conflict",
    ]
    for finding in findings:
        assert finding["status"] == "BLOCKED" and finding["severity"] == "error"
        assert finding["delta"] is finding["threshold"] is None
        assert finding["candidate"] == []
        assert [
            (s["line"], s["normalized_value"], s["unit_error"]) for s in finding["baseline"]
        ] == [(2, "1", None), (3, "1", None), (4, None, "incompatible")]


def test_ac05_blockers_both_repeated(compare_csv):
    a = voltage("1") + "D,voltage,1,V\n"
    b = voltage("99") + "D,voltage,98,V\n"
    report = compare_csv(a, b, exit_code=1)
    assert report["summary"]["shift"] == 0
    assert [f["code"] for f in report["findings"]] == [
        "duplicate_in_baseline",
        "duplicate_in_candidate",
    ]
    for finding in report["findings"]:
        assert finding["delta"] is finding["threshold"] is None
        assert [r["raw_value"] for r in finding["baseline"]] == ["1", "1"]
        assert [r["raw_value"] for r in finding["candidate"]] == ["99", "98"]


@pytest.mark.parametrize(
    ("item", "canonical", "prefix1", "prefix2", "factors"),
    [
        ("voltage", "V", "mV", "uV", ("0.001", "0.000001")),
        ("current", "A", "mA", "uA", ("0.001", "0.000001")),
        ("resistance", "ohm", "kohm", "Mohm", ("1000", "1000000")),
        ("time", "s", "ms", "us", ("0.001", "0.000001")),
        ("frequency", "Hz", "kHz", "MHz", ("1000", "1000000")),
    ],
)
def test_ac06_units_table(compare_csv, item, canonical, prefix1, prefix2, factors):
    a = HEADER + f"a,{item},1,{canonical}\nb,{item},1,{prefix1}\nc,{item},1,{prefix2}\n"
    b = (
        HEADER
        + f"a,{item},1,{canonical}\nb,{item},{factors[0]},{canonical}\nc,{item},{factors[1]},{canonical}\n"
    )
    report = compare_csv(a, b, exit_code=0)
    assert report["summary"]["keys"] == report["summary"]["ok"] == 3
    assert report["summary"]["ok_changed"] == 0


@pytest.mark.parametrize(
    ("token", "reason"),
    [
        ("", "empty"),
        (" \t ", "empty"),
        ("MV", "unknown"),
        ("µV", "unknown"),
        ("μV", "unknown"),
        ("v", "unknown"),
        ("A", "incompatible"),
        (" kohm ", "incompatible"),
    ],
)
def test_ac06_units_errors(compare_csv, token, reason):
    a = HEADER + "D,voltage,5, mV \n"
    b = HEADER + f"D,voltage,5,{token}\n"
    (finding,) = compare_csv(a, b, exit_code=1)["findings"]
    assert finding["code"] == "unit_conflict"
    assert finding["baseline"][0]["normalized_value"] == "0.005"
    assert finding["baseline"][0]["unit_error"] is None
    assert finding["candidate"][0]["unit_error"] == reason
    assert finding["candidate"][0]["normalized_value"] is None
    assert finding["candidate"][0]["raw_unit"] == token

    (identical,) = compare_csv(b, b, exit_code=1)["findings"]
    assert identical["code"] == "unit_conflict"
    for side in ("baseline", "candidate"):
        assert identical[side][0]["unit_error"] == reason
        assert identical[side][0]["normalized_value"] is None


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("+.5", "0.5"),
        ("1.", "1"),
        ("-0", "0"),
        ("+0.00e-999", "0"),
        ("  -01.200E+002\t", "-120"),
        ("1e-999", "0." + "0" * 998 + "1"),
        ("9" * 64, "9" * 64),
        ("0" * 63 + ".5", "0.5"),
    ],
)
def test_ac07_values_accepted(compare_csv, raw, normalized):
    (finding,) = compare_csv(voltage(raw), HEADER, exit_code=1)["findings"]
    (source,) = finding["baseline"]
    assert source["raw_value"] == raw
    assert source["normalized_value"] == normalized


@pytest.mark.parametrize(
    "raw",
    [
        "",
        " \t",
        "abc",
        "1,000",
        "NaN",
        "-inf",
        "+Infinity",
        "+NaN",
        "infinity",
        "9" * 65,
        "0" * 64 + ".0",
        "1e1000",
        ".1e-0001",
        ".",
        "1_000",
        "1 2",
        "５",
        "\u00a01",
    ],
)
def test_ac07_values_rejected_even_on_blocked_keys(compare_csv, raw):
    bad = f'D,voltage,"{raw}",unknown\n'
    for a, line in [(HEADER + bad, 2), (voltage("1") + bad, 3)]:
        message = compare_csv(a, HEADER, exit_code=2)
        assert f"baseline a.csv line {line}" in message
        assert "value" in message and repr(raw) in message


@pytest.mark.parametrize(
    ("a", "b", "delta", "limit"),
    [
        ("2", "2.10", None, None),
        ("2.101", "2", None, None),
        ("-0.02", "0.03", None, None),
        ("2", "2.101", "0.101", "0.1"),
        ("-2", "-2.11", "-0.11", "0.1"),
        ("-0", "0.05", None, None),
        ("-0", "0.0501", "0.0501", "0.05"),
        ("2", "2.1" + "0" * 28 + "1", "0.1" + "0" * 28 + "1", "0.1"),
        ("-3", "3", "6", "0.15"),
    ],
)
def test_ac08_threshold(compare_csv, a, b, delta, limit):
    report = compare_csv(voltage(a), voltage(b), exit_code=int(delta is not None))
    if delta is None:
        assert report["summary"]["ok"] == report["summary"]["ok_changed"] == 1
        assert not report["findings"]
    else:
        (finding,) = report["findings"]
        assert finding["status"] == "SHIFT" and finding["severity"] == "warning"
        assert finding["code"] == "value_shift"
        assert (finding["delta"], finding["threshold"]) == (delta, limit)


def test_ac08_threshold_exact_extremes(compare_csv):
    # A tiny scaled addend is still present at the opposite exponent bound.
    tiny = "-." + "0" * 63 + "1e-999"
    huge = "9" * 64 + "e999"
    with localcontext() as caller:
        caller.prec = 3
        caller.traps[Inexact] = True
        (finding,) = compare_csv(HEADER + f"D,voltage,{tiny},uV\n", voltage(huge), exit_code=1)[
            "findings"
        ]
        assert caller.prec == 3 and caller.traps[Inexact]
    assert finding["delta"] == "9" * 64 + "0" * 999 + "." + "0" * 1068 + "1"
    assert finding["threshold"] == "0.05"

    settings = json.loads(RULES.read_bytes())
    fraction = "." + "9" * 64
    settings["rel_tol"] = fraction
    (finding,) = compare_csv(voltage(fraction), voltage("2"), rules=settings, exit_code=1)[
        "findings"
    ]
    assert finding["threshold"] == "0." + str((10**64 - 1) ** 2)


def test_ac09_rules_changes(compare_csv):
    a, b = voltage("2"), voltage("2.10")
    defaults = compare_csv(a, b, exit_code=0)
    assert compare_csv(a, b, rules=RULES, exit_code=0) == defaults
    settings = json.loads(RULES.read_bytes())
    assert defaults["rules"] == settings
    settings["rel_tol"] = "0"
    report = compare_csv(a, b, rules=settings, exit_code=1)
    assert report["rules"] == settings
    assert report["findings"][0]["threshold"] == "0.05"
    settings["abs_tol"]["voltage"] = "0.10"
    assert compare_csv(a, b, rules=settings, exit_code=0)["rules"] == settings
    settings["abs_tol"]["voltage"] = "0"
    report = compare_csv(voltage("-0"), voltage("1e-999"), rules=settings, exit_code=1)
    assert report["findings"][0]["threshold"] == "0"


def test_ac09_rules_bom_and_last_member(compare_csv):
    text = RULES.read_text(encoding="utf-8").replace(
        '"rel_tol": "0.05"', '"rel_tol": -1, "rel_tol": "+0E+1"'
    )
    report = compare_csv(voltage("2"), voltage("2.10"), rules="\ufeff" + text, exit_code=1)
    assert report["rules"]["rel_tol"] == "+0E+1"


def test_ac09_rules_large_discarded_values(compare_csv):
    defaults = RULES.read_text(encoding="utf-8")
    rows = voltage("2")
    large = "1" * 4301
    nested = "[" * 2500 + '{"x":"[\\"}"}' + "]" * 2500
    for value in (large, nested):
        text = '{"rel_tol":' + value + "," + defaults[1:]
        assert compare_csv(rows, rows, rules=text, exit_code=0)["rules"] == json.loads(defaults)
        final = defaults.rstrip()[:-1] + ',"rel_tol":' + value + "}"
        assert "rel_tol" in compare_csv(rows, rows, rules=final, exit_code=2)
    for invalid in ("NaN", nested[:-1], nested.replace('"x":', '"x":0,')):
        text = '{"rel_tol":' + invalid + "," + defaults[1:]
        assert "rules rules.json" in compare_csv(rows, rows, rules=text, exit_code=2)


@pytest.mark.parametrize(
    "invalid",
    [
        "{",
        b"\xff",
        "null",
        "[]",
        "{}",
        '{"bad":NaN}',
        '{"version":"1"}',
        ("unknown", "0"),
        ("version", "2"),
        ("version", 1),
        ("rel_tol", None),
        ("rel_tol", 0),
        ("rel_tol", "-0.0001"),
        ("rel_tol", " 1"),
        ("rel_tol", "NaN"),
        ("abs_tol", []),
        ("abs_tol", {"voltage": "0"}),
        ("abs_tol.extra", "0"),
        ("abs_tol.time", -1),
        ("abs_tol.time", "0 "),
        ("abs_tol.resistance", "-1e-999"),
        ("abs_tol.current", False),
        ("abs_tol.frequency", "1e1000"),
        ("abs_tol.voltage", "0" * 65),
    ],
)
def test_ac09_rules_invalid(compare_csv, invalid):
    if isinstance(invalid, tuple):
        key, value = invalid
        rules = json.loads(RULES.read_bytes())
        if key.startswith("abs_tol."):
            rules["abs_tol"][key.split(".")[1]] = value
        else:
            rules[key] = value
    else:
        rules = invalid
    message = compare_csv(voltage("1"), voltage("42"), rules=rules, exit_code=2)
    assert "rules rules.json" in message


def test_ac09_rules_library_errors(tmp_path):
    with pytest.raises(BatchDiffError, match="rules gone.json"):
        compare("samples/baseline.csv", "samples/candidate.csv", tmp_path / "gone.json")
