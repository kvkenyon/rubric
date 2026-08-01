from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from rubric.cli import main
from rubric.engine.ast_grep import parse_version
from rubric.engine.ast_grep import AstGrepEngine
from rubric.models import RuleExample, RuleTestRequest
from rubric.workspace import initialize_workspace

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
def test_candidate_examples_use_real_ast_grep_test_harness() -> None:
    executable = require_supported_ast_grep()
    request = RuleTestRequest(
        "require-requests-timeout",
        {
            "id": "require-requests-timeout",
            "language": "Python",
            "severity": "warning",
            "message": "Pass timeout= to requests calls",
            "rule": {
                "all": [
                    {
                        "any": [
                            {"pattern": "requests.get($$$ARGS)"},
                            {"pattern": "requests.post($$$ARGS)"},
                        ]
                    },
                    {
                        "not": {
                            "has": {
                                "stopBy": "end",
                                "kind": "keyword_argument",
                                "regex": "^timeout\\s*=",
                            }
                        }
                    },
                ]
            },
        },
        (
            RuleExample("get with timeout", 'requests.get(url, timeout=5)'),
            RuleExample("post with timeout", 'requests.post(url, timeout=5)'),
            RuleExample("unrelated", 'urllib.request.urlopen(url)'),
        ),
        (
            RuleExample("get missing timeout", 'requests.get(url)'),
            RuleExample("post missing timeout", 'requests.post(url)'),
            RuleExample("get other kwargs", 'requests.get(url, headers=headers)'),
        ),
    )
    result = AstGrepEngine(executable).test_rule(request)
    assert result.passed, result.diagnostics
    assert result.passed_examples == result.total_examples == 6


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


@pytest.mark.e2e
def test_demo_runs_real_repair_approval_check_fix_and_preview() -> None:
    require_supported_ast_grep()
    process = subprocess.run(
        [str(ROOT / "demo/run.sh")],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert "Attempt 1/5 failed engine tests" in process.stdout
    assert "Testing examples… 6/6 passed" in process.stdout
    assert "1: failed (5/6 examples)" in process.stdout
    assert "Source: AGENTS.md:5" in process.stdout
    assert "Rubric: 1 violation." in process.stdout
    assert "Rubric: no violations." in process.stdout
    assert "Preview only; no files changed." in process.stdout


@pytest.mark.e2e
def test_staged_check_uses_real_git_selection_and_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    require_supported_ast_grep()
    initialize_workspace(tmp_path)
    (tmp_path / "staged.py").write_text('print("staged")\n', encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "staged.py"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    assert main(["check", "--staged"]) == 1
    output = capsys.readouterr().out
    assert output.startswith(
        "staged.py:1:1: warning [no-print-in-library] Use logging instead of print()"
    )
