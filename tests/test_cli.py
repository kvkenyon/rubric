import io
import json
from pathlib import Path

import pytest

import rubric.cli
from rubric.engine.protocol import EngineStatus, EngineStatusKind
from rubric.errors import EngineError
from rubric.models import EngineMatch, Severity


class StubEngine:
    def __init__(self, status: EngineStatus, matches: list[EngineMatch] | None = None) -> None:
        self.status = status
        self.matches = matches or []

    def doctor(self) -> EngineStatus:
        return self.status

    def scan(self, paths, bundle, enabled_rule_ids):
        return self.matches


class FailingEngine(StubEngine):
    def scan(self, paths, bundle, enabled_rule_ids):
        raise EngineError("engine scan failed")


def invoke(arguments: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = rubric.cli.main(arguments, stdout=stdout, stderr=stderr)
    return exit_code, stdout.getvalue(), stderr.getvalue()


@pytest.mark.parametrize(
    ("kind", "expected_exit"),
    [
        (EngineStatusKind.USABLE, 0),
        (EngineStatusKind.MISSING, 2),
        (EngineStatusKind.UNSUPPORTED, 2),
        (EngineStatusKind.ERROR, 2),
    ],
)
def test_doctor_exit_paths(
    monkeypatch: pytest.MonkeyPatch,
    kind: EngineStatusKind,
    expected_exit: int,
) -> None:
    engine = StubEngine(EngineStatus(kind, "ast-grep", "0.45.0", f"{kind.value} detail"))
    monkeypatch.setattr(rubric.cli, "_engine", lambda: engine)
    exit_code, stdout, stderr = invoke(["doctor"])
    assert exit_code == expected_exit
    assert stdout == f"{kind.value}: {kind.value} detail\n"
    assert stderr == ""


def test_check_clean_exit_zero(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = tmp_path / "rubric.toml"
    config.write_text('schema_version = 1\nbundle = "python-default@1"\n', encoding="utf-8")
    source = tmp_path / "clean.py"
    source.write_text("pass\n", encoding="utf-8")
    engine = StubEngine(EngineStatus(EngineStatusKind.USABLE, "ast-grep", "0.45.0", "usable"))
    monkeypatch.setattr(rubric.cli, "_engine", lambda: engine)
    exit_code, stdout, stderr = invoke(["check", "--config", str(config), str(source)])
    assert exit_code == 0
    assert stdout == "Rubric: no violations.\n"
    assert stderr == ""


def test_check_violation_exit_one_and_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = tmp_path / "rubric.toml"
    config.write_text('schema_version = 1\nbundle = "python-default@1"\n', encoding="utf-8")
    source = tmp_path / "bad.py"
    source.write_text("print('bad')\n", encoding="utf-8")
    match = EngineMatch(
        "no-print-in-library",
        Severity.WARNING,
        str(source),
        1,
        1,
        "Use logging instead of print() in library code",
    )
    engine = StubEngine(EngineStatus(EngineStatusKind.USABLE, "ast-grep", "0.45.0", "usable"), [match])
    monkeypatch.setattr(rubric.cli, "_engine", lambda: engine)
    exit_code, stdout, stderr = invoke(
        ["check", "--format", "json", "--config", str(config), str(source)]
    )
    assert exit_code == 1
    document = json.loads(stdout)
    assert document["status"] == "violations"
    assert document["findings"][0]["house_rule"] == "Do not use print() in library code."
    assert stderr == ""


def test_malformed_configuration_exit_two_in_both_formats(tmp_path: Path) -> None:
    config = tmp_path / "rubric.toml"
    config.write_text("schema_version = ", encoding="utf-8")
    source = tmp_path / "project.py"
    source.write_text("pass\n", encoding="utf-8")
    exit_code, stdout, stderr = invoke(["check", "--config", str(config), str(source)])
    assert exit_code == 2
    assert stdout == ""
    assert "malformed configuration" in stderr

    exit_code, stdout, stderr = invoke(
        ["check", "--format", "json", "--config", str(config), str(source)]
    )
    assert exit_code == 2
    assert json.loads(stdout)["status"] == "error"
    assert "malformed configuration" in json.loads(stdout)["errors"][0]
    assert stderr == ""


def test_missing_path_exit_two(tmp_path: Path) -> None:
    config = tmp_path / "rubric.toml"
    config.write_text("schema_version = 1\n", encoding="utf-8")
    exit_code, _, stderr = invoke(["check", "--config", str(config), str(tmp_path / "missing.py")])
    assert exit_code == 2
    assert "check path(s) not found" in stderr


def test_engine_runtime_error_exit_two(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = tmp_path / "rubric.toml"
    config.write_text("schema_version = 1\n", encoding="utf-8")
    source = tmp_path / "project.py"
    source.write_text("pass\n", encoding="utf-8")
    engine = FailingEngine(EngineStatus(EngineStatusKind.USABLE, "ast-grep", "0.45.0", "usable"))
    monkeypatch.setattr(rubric.cli, "_engine", lambda: engine)
    exit_code, stdout, stderr = invoke(["check", "--config", str(config), str(source)])
    assert exit_code == 2
    assert stdout == ""
    assert stderr == "rubric: error: engine scan failed\n"


def test_check_staged_selects_git_paths_and_rejects_path_mix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "rubric.toml").write_text("schema_version = 1\n", encoding="utf-8")
    source = tmp_path / "staged.py"
    source.write_text("pass\n", encoding="utf-8")
    engine = StubEngine(EngineStatus(EngineStatusKind.USABLE, "ast-grep", "0.45.0", "usable"))
    monkeypatch.setattr(rubric.cli, "_engine", lambda: engine)
    monkeypatch.setattr(rubric.cli, "select_staged_files", lambda root: (Path("staged.py"),))
    monkeypatch.chdir(tmp_path)
    exit_code, stdout, stderr = invoke(["check", "--staged"])
    assert (exit_code, stdout, stderr) == (0, "Rubric: no violations.\n", "")

    exit_code, _, stderr = invoke(["check", "--staged", "staged.py"])
    assert exit_code == 2
    assert "cannot be combined" in stderr
