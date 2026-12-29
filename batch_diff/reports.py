"""Render one comparison and publish a complete, dedicated report directory."""

import csv
import io
import json
import os
import stat
import tempfile
from contextlib import ExitStack, suppress
from pathlib import Path
from typing import TextIO

from .inputs import CSV_SENTINEL, BatchDiffError

NAMES = {"report.json", "findings.csv", "report.md"}
CSV_FIELDS = (
    "device_id",
    "test_item",
    "status",
    "code",
    "severity",
    "canonical_unit",
    "delta",
    "threshold",
    "baseline",
    "candidate",
)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_csv(report: dict, stream: TextIO) -> None:
    stream.write(",".join(CSV_FIELDS) + "\n")
    # csv.writer needs CRLF to quote *both* CR and LF inside a field.
    # Replace just the record terminator, leaving embedded newlines untouched.
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, escapechar=CSV_SENTINEL)
    for finding in report["findings"]:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(
            _json(finding[key]) if key in ("baseline", "candidate") else finding[key]
            for key in CSV_FIELDS
        )
        stream.write(buffer.getvalue()[:-2] + "\n")


MARKDOWN_ESCAPES = str.maketrans(
    {
        "`": r"\u0060",
        "|": r"\u007c",
        "<": r"\u003c",
        ">": r"\u003e",
    }
)


def _literal(text: str) -> str:
    # Quoted JSON preserves edge whitespace and makes CR/LF visible. Keep
    # Markdown delimiters and HTML out of the enclosing inline code span.
    escaped = _json(text).translate(MARKDOWN_ESCAPES)
    return f"`{escaped}`"


def _markdown(report: dict):
    yield "# Batch comparison"
    yield ""
    for side, info in report["inputs"].items():
        yield f"- {side.title()} {_literal(info['file'])} ({info['rows']} rows)"
    yield ""
    yield "## Summary"
    yield ""
    summary = report["summary"]
    for key in ("keys", "ok", "ok_changed", "shift", "blocked", "findings"):
        yield f"- {key} = {summary[key]}"
    yield ""
    yield "### Counts by code"
    yield ""
    for code, count in summary["by_code"].items():
        yield f"- {code} = {count}"
    yield ""
    yield "## Effective rules"
    yield ""
    yield "~~~json"
    yield json.dumps(report["rules"], indent=2, sort_keys=True)
    yield "~~~"
    yield ""
    yield "## Findings"
    if not report["findings"]:
        yield ""
        yield "No findings."
    for index, finding in enumerate(report["findings"], 1):
        unit = finding["canonical_unit"]
        yield ""
        yield f"### {index}. {_literal(finding['device_id'])} / {finding['test_item']}"
        yield ""
        yield f"{finding['status']} — {finding['code']} ({finding['severity']})"
        yield ""
        if finding["delta"] is None:
            yield "Delta and threshold unavailable."
        else:
            yield f"Delta {finding['delta']} {unit}, threshold {finding['threshold']} {unit}."
        yield ""
        for side in ("baseline", "candidate"):
            if not finding[side]:
                yield f"- {side.title()} missing"
            for source in finding[side]:
                normalized = source["normalized_value"]
                result = "unavailable" if normalized is None else f"{normalized} {unit}"
                yield (
                    f"- {side.title()} {_literal(source['file'])} line {source['line']}"
                    f" — device {_literal(source['raw_device_id'])}, item {_literal(source['raw_test_item'])},"
                    f" value {_literal(source['raw_value'])}, unit {_literal(source['raw_unit'])},"
                    f" normalized {result}, unit error {source['unit_error'] or 'none'}"
                )


def _render(report: dict, directory: Path) -> None:
    with (directory / "report.json").open("x", encoding="utf-8", newline="") as stream:
        stream.write(_json(report) + "\n")
    with (directory / "findings.csv").open("x", encoding="utf-8", newline="") as stream:
        _write_csv(report, stream)
    with (directory / "report.md").open("x", encoding="utf-8", newline="") as stream:
        for line in _markdown(report):
            stream.write(line + "\n")


def _check_destination(out: Path, force: bool, inputs: list[Path]) -> dict[str, int] | None:
    """Return the modes of existing reports, or None for a new directory."""
    if not out.parent.is_dir():
        raise BatchDiffError(f"output parent {out.parent.name!r} must be an existing directory")
    try:
        mode = out.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(mode):
        raise BatchDiffError(f"output {out.name!r} must be a directory, never a symlink")
    if not force:
        raise BatchDiffError(f"output {out.name!r} exists, use --force for a report directory")
    modes = {}
    for child in out.iterdir():
        mode = child.lstat().st_mode
        if child.name not in NAMES or not stat.S_ISREG(mode):
            raise BatchDiffError(f"unsafe entry in output directory: {child.name!r}")
        if any(child.samefile(source) for source in inputs):
            raise BatchDiffError(f"output {child.name!r} aliases an input file")
        modes[child.name] = mode
    return modes


def _publish(staged: Path, out: Path, backup: Path, previous: dict[str, int] | None) -> None:
    if previous is None:
        os.replace(staged, out)
        return

    # Keep replacements private even under a permissive umask.
    staged.chmod(0o700)
    for name in NAMES:
        (staged / name).chmod(previous.get(name, 0o600) & 0o600)

    rollback = ExitStack()
    try:
        if out.samefile("."):
            # Replacing the directory would detach the caller from its cwd.
            backup.mkdir()
            for name in sorted(NAMES):
                target = out / name
                if name in previous:
                    target.rename(backup / name)
                    rollback.callback((backup / name).rename, target)
                os.replace(staged / name, target)
                rollback.callback(target.unlink)
        else:
            out.rename(backup)
            rollback.callback(backup.rename, out)
            os.replace(staged, out)
    except OSError as failure:
        try:
            rollback.close()
        except OSError as restore:
            raise BatchDiffError(
                f"{failure}. Rollback failed: {restore}. Recover previous reports "
                f"from {backup} into {out}"
            ) from restore
        with suppress(OSError):
            backup.rmdir()  # Empty after a successful in-place rollback.
        raise


def _discard(directory: Path) -> None:
    # Only remove known files. This needs no directory traversal descriptors.
    for name in NAMES:
        with suppress(OSError):
            (directory / name).unlink(missing_ok=True)
    with suppress(OSError):
        directory.rmdir()


def write_reports(report: dict, out: Path, *, force: bool, inputs: list[Path]) -> None:
    """Prepare all files on the destination filesystem before replacing any report."""
    _check_destination(out, force, inputs)
    # Resolve link/.. before tempfile normalizes the parent. Never follow a
    # final symlink. The special names . and .. denote directories themselves.
    if out.name in ("", ".."):
        out = out.resolve(strict=True)
    else:
        out = out.parent.resolve(strict=True) / out.name
    temporary = Path(tempfile.mkdtemp(dir=out.parent, prefix=".batch-diff-"))
    staged, backup = temporary / "new", temporary / "old"
    try:
        staged.mkdir()
        _render(report, staged)
        previous = _check_destination(out, force, inputs)
        _publish(staged, out, backup, previous)
        # Only a committed publication makes it safe to discard old reports.
        if previous is not None:
            _discard(backup)
    finally:
        _discard(staged)
        with suppress(OSError):
            temporary.rmdir()
