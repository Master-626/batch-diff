"""Align batches and make decisions without CLI or renderer dependencies."""

from decimal import Context, Decimal, localcontext
from operator import itemgetter
from pathlib import Path

from .inputs import CANONICAL_UNITS, Batch, BatchDiffError, Reading, load_rules, read_batch

CODES = (
    "missing_in_baseline",
    "missing_in_candidate",
    "duplicate_in_baseline",
    "duplicate_in_candidate",
    "unit_conflict",
    "value_shift",
)

# Scaled readings lie between positions -1069 and +1068 (64 digits,
# exponent up to 999, unit exponent up to 6). Allow the full span plus
# a carry on subtraction. Tolerance products need at most 128 digits.
PRECISION = 2 * (64 + 999 + 6) + 1


def _plain(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if not value:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _source(file: str, row: Reading) -> dict:
    return {
        "file": file,
        "line": row.line,
        "raw_device_id": row.raw_device_id,
        "raw_test_item": row.raw_test_item,
        "raw_value": row.raw_value,
        "raw_unit": row.raw_unit,
        "normalized_value": _plain(row.normalized),
        "unit_error": row.unit_error,
    }


def _blockers(left: list[Reading], right: list[Reading]) -> list[str]:
    codes = []
    if not left:
        codes.append("missing_in_baseline")
    if not right:
        codes.append("missing_in_candidate")
    if len(left) > 1:
        codes.append("duplicate_in_baseline")
    if len(right) > 1:
        codes.append("duplicate_in_candidate")
    if any(row.unit_error for row in left) or any(row.unit_error for row in right):
        codes.append("unit_conflict")
    return codes


def _compare(baseline: Batch, candidate: Batch, rules: dict) -> dict:
    relative = Decimal(rules["rel_tol"])
    absolute = {item: Decimal(text) for item, text in rules["abs_tol"].items()}
    keys = baseline.groups.keys() | candidate.groups.keys()
    if not keys:
        raise BatchDiffError(
            f"no data rows in baseline {baseline.file} or candidate {candidate.file}"
        )

    ok = changed = shift = blocked = 0
    by_code = dict.fromkeys(CODES, 0)
    findings = []
    for key in keys:
        device, item = key
        left = baseline.groups.get(key, [])
        right = candidate.groups.get(key, [])
        codes = _blockers(left, right)
        if codes:
            blocked += 1
            status, severity = "BLOCKED", "error"
            delta = threshold = None
        else:
            a, b = left[0].normalized, right[0].normalized
            delta = b - a
            threshold = max(absolute[item], relative * abs(a))
            if abs(delta) <= threshold:
                ok += 1
                changed += delta != 0
                continue
            shift += 1
            status, severity = "SHIFT", "warning"
            codes = ["value_shift"]

        evidence = {
            "device_id": device,
            "test_item": item,
            "status": status,
            "severity": severity,
            "canonical_unit": CANONICAL_UNITS[item],
            "delta": _plain(delta),
            "threshold": _plain(threshold),
            "baseline": [_source(baseline.file, row) for row in left],
            "candidate": [_source(candidate.file, row) for row in right],
        }
        for code in codes:
            by_code[code] += 1
            findings.append({"code": code, **evidence})

    # Stable sorting preserves the rank order of independent blockers per key.
    findings.sort(key=itemgetter("device_id", "test_item"))
    return {
        "schema_version": "1",
        "inputs": {"baseline": baseline.metadata(), "candidate": candidate.metadata()},
        "rules": rules,
        "summary": {
            "keys": len(keys),
            "ok": ok,
            "ok_changed": changed,
            "shift": shift,
            "blocked": blocked,
            "findings": len(findings),
            "by_code": by_code,
        },
        "findings": findings,
    }


def compare(baseline: str | Path, candidate: str | Path, rules: str | Path | None = None) -> dict:
    """Read local files and return a version 1 report. Raise BatchDiffError on invalid input."""
    with localcontext(Context(prec=PRECISION)):
        settings = load_rules(None if rules is None else Path(rules))
        left = read_batch(Path(baseline), "baseline")
        right = read_batch(Path(candidate), "candidate")
        return _compare(left, right, settings)
