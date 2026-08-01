from pathlib import Path

import pytest

from rubric.application import run_check, select_rule_ids
from rubric.errors import ConfigurationError, EngineError
from rubric.models import EngineMatch, RubricConfig, Severity
from rubric.registry import load_bundle


class FakeEngine:
    def __init__(self, matches: list[EngineMatch]) -> None:
        self.matches = matches

    def doctor(self):  # pragma: no cover - protocol method unused by application
        raise AssertionError

    def scan(self, paths, bundle, enabled_rule_ids):
        return self.matches


def test_selection_defaults_to_all_and_applies_excludes() -> None:
    bundle = load_bundle("python-default@1")
    config = RubricConfig(1, bundle.bundle_id, (), ("no-print-in-library",))
    selected = select_rule_ids(config, bundle)
    assert "no-print-in-library" not in selected
    assert len(selected) == 5


def test_selection_rejects_unknown_ids() -> None:
    bundle = load_bundle("python-default@1")
    with pytest.raises(ConfigurationError, match="unknown rule ID"):
        select_rule_ids(RubricConfig(1, bundle.bundle_id, ("unknown",), ()), bundle)


def test_check_adds_metadata_and_stably_sorts(tmp_path: Path) -> None:
    source = tmp_path / "project.py"
    source.write_text("print('x')\n", encoding="utf-8")
    bundle = load_bundle("python-default@1")
    config = RubricConfig(1, bundle.bundle_id, (), ())
    matches = [
        EngineMatch("no-print-in-library", Severity.WARNING, "z.py", 2, 1, "message"),
        EngineMatch("no-print-in-library", Severity.WARNING, "a.py", 8, 4, "message"),
    ]
    findings = run_check([source], config, bundle, FakeEngine(matches))
    assert [finding.file for finding in findings] == ["a.py", "z.py"]
    assert findings[0].house_rule == "Do not use print() in library code."
    assert findings[0].remediation.startswith("Use a module logger")


def test_unknown_engine_rule_is_runtime_error(tmp_path: Path) -> None:
    source = tmp_path / "project.py"
    source.write_text("pass\n", encoding="utf-8")
    bundle = load_bundle("python-default@1")
    match = EngineMatch("unknown", Severity.WARNING, "x.py", 1, 1, "bad")
    with pytest.raises(EngineError, match="unknown bundled rule ID"):
        run_check([source], RubricConfig(1, bundle.bundle_id, (), ()), bundle, FakeEngine([match]))
