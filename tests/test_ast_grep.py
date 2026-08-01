import json
import subprocess
from pathlib import Path

import pytest

from rubric.engine.ast_grep import AstGrepEngine, is_supported, parse_version
from rubric.engine.protocol import EngineStatusKind
from rubric.errors import EngineError, EngineNotFoundError
from rubric.registry import load_bundle


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("ast-grep 0.45.0\n", (0, 45, 0)),
        ("ast-grep 0.45.9-beta.1", (0, 45, 9)),
        ("sg 0.45.0", None),
        ("nonsense", None),
    ],
)
def test_parse_version(output: str, expected: tuple[int, int, int] | None) -> None:
    assert parse_version(output) == expected


def test_support_window() -> None:
    assert is_supported((0, 45, 0))
    assert is_supported((0, 45, 99))
    assert not is_supported((0, 44, 9))
    assert not is_supported((1, 45, 0))


def test_doctor_distinguishes_version_states(monkeypatch: pytest.MonkeyPatch) -> None:
    def completed(output: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["ast-grep"], returncode, output, "")

    engine = AstGrepEngine()
    monkeypatch.setattr(engine, "_run", lambda _: (_ for _ in ()).throw(EngineNotFoundError("missing")))
    assert engine.doctor().kind is EngineStatusKind.MISSING
    monkeypatch.setattr(engine, "_run", lambda _: completed("ast-grep 0.45.7\n"))
    assert engine.doctor().kind is EngineStatusKind.USABLE
    monkeypatch.setattr(engine, "_run", lambda _: completed("ast-grep 0.46.0\n"))
    assert engine.doctor().kind is EngineStatusKind.UNSUPPORTED
    monkeypatch.setattr(engine, "_run", lambda _: completed("unexpected\n"))
    assert engine.doctor().kind is EngineStatusKind.UNSUPPORTED
    monkeypatch.setattr(engine, "_run", lambda _: completed("", 3))
    assert engine.doctor().kind is EngineStatusKind.ERROR


def test_scan_normalizes_subprocess_json(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = [
        {
            "ruleId": "no-print-in-library",
            "severity": "warning",
            "file": "src/demo.py",
            "message": "Use logging instead of print() in library code",
            "range": {"start": {"line": 4, "column": 8}},
        }
    ]
    calls: list[list[str]] = []

    def fake_run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(arguments)
        if arguments == ["--version"]:
            return subprocess.CompletedProcess(arguments, 0, "ast-grep 0.45.0\n", "")
        return subprocess.CompletedProcess(arguments, 1, json.dumps(payload), "error diagnostics found")

    engine = AstGrepEngine()
    monkeypatch.setattr(engine, "_run", fake_run)
    bundle = load_bundle("python-default@1")
    matches = engine.scan(
        [Path("src")],
        bundle,
        frozenset({"no-print-in-library"}),
    )
    assert matches[0].line == 5
    assert matches[0].column == 9
    assert matches[0].file == "src/demo.py"
    assert "--threads" in calls[1]
    assert calls[1][calls[1].index("--threads") + 1] == "1"
    assert "--filter" in calls[1]


def test_scan_rejects_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = AstGrepEngine()
    responses = iter(
        [
            subprocess.CompletedProcess([], 0, "ast-grep 0.45.0\n", ""),
            subprocess.CompletedProcess([], 0, "not-json", ""),
        ]
    )
    monkeypatch.setattr(engine, "_run", lambda _: next(responses))
    bundle = load_bundle("python-default@1")
    with pytest.raises(EngineError, match="invalid JSON"):
        engine.scan([Path(".")], bundle, frozenset(rule.rule_id for rule in bundle.rules))
