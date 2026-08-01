from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from rubric.cli import main
from rubric.engine.ast_grep import parse_version

ROOT = Path(__file__).resolve().parents[1]


def require_supported_ast_grep() -> str:
    executable = shutil.which("ast-grep")
    if executable is None:
        pytest.skip("ast-grep is not installed")
    process = subprocess.run(
        [executable, "--version"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    version = parse_version(process.stdout)
    if version is None or version[:2] != (0, 45):
        pytest.skip(f"requires ast-grep 0.45.x, found {process.stdout.strip()}")
    return executable


@pytest.mark.e2e
def test_recovered_ast_grep_golden_suite() -> None:
    executable = require_supported_ast_grep()
    subprocess.run(
        [executable, "test", "--config", str(ROOT / "tests/golden/astgrep/sgconfig.yml")],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.e2e
def test_installed_engine_clean_and_violating_fixtures(capsys: pytest.CaptureFixture[str]) -> None:
    require_supported_ast_grep()
    clean = ROOT / "tests/fixtures/clean/project.py"
    config = ROOT / "tests/fixtures/clean/rubric.toml"
    assert main(["check", "--config", str(config), str(clean)]) == 0
    assert capsys.readouterr().out == "Rubric: no violations.\n"

    violating = ROOT / "tests/fixtures/violating/project.py"
    config = ROOT / "tests/fixtures/violating/rubric.toml"
    assert main(["check", "--config", str(config), str(violating.relative_to(ROOT))]) == 1
    assert capsys.readouterr().out == (ROOT / "tests/snapshots/check-violating.txt").read_text(
        encoding="utf-8"
    )

    assert main(
        ["check", "--format", "json", "--config", str(config), str(violating.relative_to(ROOT))]
    ) == 1
    rendered = capsys.readouterr().out
    assert rendered == (ROOT / "tests/snapshots/check-violating.json").read_text(encoding="utf-8")
    document = json.loads(rendered)
    assert document["schema_version"] == "1.0"
    assert document["status"] == "violations"
    assert {finding["rule_id"] for finding in document["findings"]} == {
        "no-em-dash-comment",
        "no-em-dash-docstring",
        "no-naive-datetime-now",
        "no-print-in-library",
        "no-silent-exception-swallow",
        "use-pathlib-not-os-path",
    }
