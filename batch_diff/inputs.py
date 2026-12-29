"""Strict CSV and rules decoding, with raw source fields kept for evidence."""

import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from itertools import chain, islice
from pathlib import Path
from threading import Lock
from typing import TextIO

# Powers of ten relative to the canonical unit (exponent zero).
UNITS = {
    "voltage": {"V": 0, "mV": -3, "uV": -6},
    "current": {"A": 0, "mA": -3, "uA": -6},
    "resistance": {"ohm": 0, "kohm": 3, "Mohm": 6},
    "time": {"s": 0, "ms": -3, "us": -6},
    "frequency": {"Hz": 0, "kHz": 3, "MHz": 6},
}
CANONICAL_UNITS = {
    item: unit for item, scales in UNITS.items() for unit, power in scales.items() if power == 0
}
KNOWN_UNITS = {unit for units in UNITS.values() for unit in units}
COLUMNS = ("device_id", "test_item", "value", "unit")
TRIM = " \t\r\n"
NUMBER = re.compile(r"[+-]?([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")
# Python 3.10's CSV reader rejects NUL and its writer treats NUL as an
# escape character. This surrogate cannot appear in strictly decoded UTF-8.
CSV_SENTINEL = "\udc00"
_CSV_LIMIT_LOCK = Lock()


class BatchDiffError(ValueError):
    """The inputs, rules or report destination violate the comparison contract."""


def _decimal(text: str) -> Decimal:
    match = NUMBER.fullmatch(text) if isinstance(text, str) else None
    if not match or len(match[1].replace(".", "")) > 64:
        raise BatchDiffError("expected a decimal string with up to 64 mantissa digits")
    return Decimal(text)


def _reject_constant(text: str):
    raise ValueError(f"invalid JSON constant {text}")


def _decode_rules(text: str):
    # No effective JSON number is legal. Avoid converting discarded integers
    # through Python's digit-limited int parser. JSON syntax is still checked.
    decoder = json.JSONDecoder(parse_int=lambda _: None, parse_constant=_reject_constant)
    try:
        return decoder.decode(text)
    except RecursionError:
        pass

    # A superseded value can exceed the decoder's nesting limit. Validate
    # deeper containers from the inside out, replacing each with null (also
    # invalid in the schema). Only the root and abs_tol may be containers.
    stack = [[]]
    start = pos = 0
    while pos < len(text):
        if text[pos] == '"':
            _, pos = decoder.raw_decode(text, pos)
            continue
        if text[pos] in "[{":
            stack[-1].append(text[start:pos])
            stack.append([])
            start = pos
        elif text[pos] in "]}":
            if len(stack) == 1:
                raise BatchDiffError("unexpected closing JSON delimiter")
            parts = stack.pop()
            parts.append(text[start : pos + 1])
            value = "".join(parts)
            if len(stack) > 2:
                decoder.decode(value)
                value = "null"
            stack[-1].append(value)
            start = pos + 1
        pos += 1
    if len(stack) != 1:
        raise BatchDiffError("unterminated JSON container")
    return decoder.decode("".join(stack[0]) + text[start:])


def load_rules(path: Path | None) -> dict:
    if path is None:
        return {
            "version": "1",
            "rel_tol": "0.05",
            "abs_tol": {
                "voltage": "0.05",
                "current": "0.001",
                "resistance": "1",
                "time": "0.001",
                "frequency": "1",
            },
        }
    try:
        text = path.read_bytes().decode("utf-8").removeprefix("\ufeff")
        rules = _decode_rules(text)
        if not isinstance(rules, dict) or rules.keys() != {"version", "rel_tol", "abs_tol"}:
            raise BatchDiffError("expected exactly version, rel_tol and abs_tol")
        if rules["version"] != "1":
            raise BatchDiffError('expected version "1"')
        absolute = rules["abs_tol"]
        if not isinstance(absolute, dict) or absolute.keys() != UNITS.keys():
            raise BatchDiffError(f"abs_tol requires exactly {', '.join(UNITS)}")
        tolerances = {"rel_tol": rules["rel_tol"]}
        tolerances.update({f"abs_tol.{item}": value for item, value in absolute.items()})
        for name, value in tolerances.items():
            if not isinstance(value, str):
                raise BatchDiffError(f"{name}: expected a decimal string")
            try:
                if _decimal(value) < 0:
                    raise BatchDiffError("negative tolerance")
            except BatchDiffError as exc:
                raise BatchDiffError(f"{name} {value!r}: {exc}") from exc
        return rules
    except (OSError, ValueError, RecursionError) as exc:
        raise BatchDiffError(f"rules {path.name}: {exc}") from exc


@dataclass(slots=True)
class Reading:
    line: int
    raw_device_id: str
    raw_test_item: str
    raw_value: str
    raw_unit: str
    normalized: Decimal | None
    unit_error: str | None


@dataclass
class Batch:
    file: str
    rows: int
    extra_columns: list[str]
    groups: dict[tuple[str, str], list[Reading]]

    def metadata(self) -> dict:
        return {"file": self.file, "rows": self.rows, "extra_columns": self.extra_columns}


def _header(fields: list[str]) -> list[str]:
    if not fields:
        raise BatchDiffError("missing header")
    names = []
    seen = set()
    for index, field in enumerate(fields, 1):
        name = field.strip(TRIM)
        if not name:
            raise BatchDiffError(f"empty header at column {index}")
        if name in seen:
            raise BatchDiffError(f"duplicate header {name!r} at column {index}")
        seen.add(name)
        names.append(name)
    for name in COLUMNS:
        if name not in seen:
            raise BatchDiffError(f"missing required column {name!r}")
    return names


def _reading(line: int, device: str, item: str, value: str, unit: str):
    device_id = device.strip(TRIM)
    test_item = item.strip(TRIM)
    if not device_id:
        raise BatchDiffError(f"empty device_id {device!r}")
    if test_item not in UNITS:
        raise BatchDiffError(f"unknown test_item {item!r}")
    try:
        number = _decimal(value.strip(TRIM))
    except BatchDiffError as exc:
        raise BatchDiffError(f"invalid value {value!r}: {exc}") from exc

    token = unit.strip(TRIM)
    scale = UNITS[test_item].get(token)
    error = None
    if scale is not None:
        normalized = number.scaleb(scale)
    else:
        normalized = None
        if not token:
            error = "empty"
        elif token in KNOWN_UNITS:
            error = "incompatible"
        else:
            error = "unknown"
    return (device_id, test_item), Reading(line, device, item, value, unit, normalized, error)


def _lines(stream: TextIO):
    return chain([stream.readline().removeprefix("\ufeff")], stream)


def _quote_column(stream: TextIO, start: int, end: int) -> int:
    """Replay just the failed record to locate an error from csv.reader."""
    stream.seek(0)
    column, state = 1, "start"
    for text in islice(_lines(stream), start - 1, end):
        for char in text:
            if state == "quoted":
                if char == '"':
                    state = "closed"
            elif char == ",":
                column += 1
                state = "start"
            elif char == '"' and state in ("start", "closed"):
                state = "quoted"  # Opening quote or the second of a doubled pair.
            elif state == "closed" or char in "\r\n":
                return column
            else:
                state = "plain"
    return column


def _read_csv(stream: TextIO, filename: str) -> Batch:
    line = 1
    names = []
    try:
        lines = _lines(stream)
        if sys.version_info < (3, 11):
            lines = (text.replace("\0", CSV_SENTINEL) for text in lines)
        reader = csv.reader(lines, strict=True)
        records = reader
        if sys.version_info < (3, 11):
            records = ([field.replace(CSV_SENTINEL, "\0") for field in row] for row in reader)
        names = _header(next(records, []))
        device, item, value, unit = (names.index(name) for name in COLUMNS)
        extras = [name for name in names if name not in COLUMNS]
        groups = defaultdict(list)
        rows = 0
        while True:
            line = reader.line_num + 1
            fields = next(records, None)
            if fields is None:
                break
            if len(fields) != len(names):
                raise BatchDiffError(f"expected {len(names)} columns, got {len(fields)}")
            key, reading = _reading(line, fields[device], fields[item], fields[value], fields[unit])
            groups[key].append(reading)
            rows += 1
        return Batch(filename, rows, extras, groups)
    except UnicodeDecodeError as exc:
        # TextIOWrapper may have decoded ahead of the current record.
        offset = stream.buffer.tell() - len(exc.object) + exc.start
        raise BatchDiffError(f"invalid UTF-8 at byte offset {offset}") from exc
    except csv.Error as exc:
        location = f"line {line}"
        if stream.seekable():
            column = _quote_column(stream, line, reader.line_num)
            location += f" column {column}"
            if column <= len(names):
                location += f" ({json.dumps(names[column - 1], ensure_ascii=False)})"
        raise BatchDiffError(f"{location}: {exc}") from exc
    except BatchDiffError as exc:
        raise BatchDiffError(f"line {line}: {exc}") from exc


def read_batch(path: Path, side: str) -> Batch:
    try:
        with path.open(encoding="utf-8", newline="") as stream, _CSV_LIMIT_LOCK:
            # Long notes require a larger limit. It is shared by all CSV readers.
            previous_limit = csv.field_size_limit(sys.maxsize)
            try:
                return _read_csv(stream, path.name)
            finally:
                csv.field_size_limit(previous_limit)
    except (OSError, BatchDiffError) as exc:
        raise BatchDiffError(f"{side} {path.name} {exc}") from exc
