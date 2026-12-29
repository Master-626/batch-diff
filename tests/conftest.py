import json
import shutil
import sys
import sysconfig
from itertools import count
from pathlib import Path

import pytest

from batch_diff.__main__ import main


@pytest.fixture(scope="session")
def console_command():
    """Use this interpreter's console script, or run the checkout before installation."""
    script = shutil.which("batch-diff", path=sysconfig.get_path("scripts"))
    return [script] if script else [sys.executable, "-m", "batch_diff"]


@pytest.fixture
def cli(capsys):
    """Exercise CLI validation and exit codes in process, including injected failures."""

    def invoke(*args, exit_code):
        result = main(list(map(str, args)))
        stdout, stderr = capsys.readouterr()
        assert result == exit_code, (stdout, stderr)
        if result == 2:
            assert stderr and not stdout
            return stderr
        assert stdout and not stderr
        return stdout

    return invoke


@pytest.fixture
def compare_csv(tmp_path, cli):
    """Use fresh paths for every case. Pass full file contents or existing paths."""
    cases = count()

    def run(baseline, candidate, *, exit_code, rules=None):
        directory = tmp_path / str(next(cases))
        directory.mkdir()
        out = directory / "reports"

        def file(name, content):
            if isinstance(content, Path):
                return content
            path = directory / name
            path.write_bytes(content.encode() if isinstance(content, str) else content)
            return path

        args = [file("a.csv", baseline), file("b.csv", candidate), "--out", out]
        if rules is not None:
            if isinstance(rules, dict):
                rules = json.dumps(rules)
            args.extend(["--rules", file("rules.json", rules)])
        message = cli(*args, exit_code=exit_code)
        if exit_code == 2:
            assert not out.exists()
            return message
        assert {p.name for p in out.iterdir()} == {"report.json", "report.md", "findings.csv"}
        report = json.loads((out / "report.json").read_bytes())
        counts = report["summary"]
        assert message == (
            f"keys={counts['keys']} ok={counts['ok']} shift={counts['shift']} "
            f"blocked={counts['blocked']} findings={counts['findings']}\n"
        )
        return report

    return run
