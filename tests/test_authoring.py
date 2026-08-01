from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from rubric.authoring import author_rule
from rubric.errors import AuthoringError, WorkspaceError
from rubric.models import ProviderConfig, RuleTestResult
from rubric.provider import CommandProvider
from rubric.rules import approve_rule
from rubric.rules import disable_rule
from rubric.intake import discover
from rubric.registry import load_bundle
from rubric.workspace import initialize_workspace


class ScriptedEngine:
    def __init__(self, results: list[bool]) -> None:
        self.results = iter(results)
        self.requests = []

    def doctor(self):  # pragma: no cover - unused by the compiler
        raise AssertionError

    def scan(self, paths, bundle, enabled_rule_ids):  # pragma: no cover - unused
        raise AssertionError

    def test_rule(self, request):
        self.requests.append(request)
        passed = next(self.results)
        total = len(request.positive) + len(request.negative)
        return RuleTestResult(
            passed,
            total if passed else 0,
            total,
            () if passed else ("Missing: negative case 1",),
            "ast-grep",
            "0.45.0",
        )


def _examples(path: Path) -> Path:
    path.write_text(
        """positive:
  - name: logging
    code: logging.info("ok")
negative:
  - name: print
    code: print("bad")
severity: warning
remediation: Use logging.
""",
        encoding="utf-8",
    )
    return path


def _response(rule_id: str = "no-print") -> dict:
    return {
        "schema_version": 1,
        "provider": {"name": "scripted", "model": "recording-v1"},
        "candidate": {
            "id": rule_id,
            "language": "Python",
            "severity": "warning",
            "message": "Use logging instead of print",
            "remediation": "Use logging.",
            "rule": {"pattern": "print($$$ARGS)"},
        },
    }


def _provider_script(path: Path, outputs: list[str]) -> Path:
    path.write_text(
        "import json, sys\n"
        "request = json.load(sys.stdin)\n"
        f"outputs = {outputs!r}\n"
        "print(outputs[min(request['attempt'] - 1, len(outputs) - 1)])\n",
        encoding="utf-8",
    )
    return path


def _workspace(tmp_path: Path):
    return initialize_workspace(tmp_path)[0]


def _provider(config: ProviderConfig, root: Path) -> CommandProvider:
    return CommandProvider(config, cwd=root)


def test_success_preserves_provider_engine_examples_and_attempt_history(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    response = json.dumps(_response())
    provider = _provider_script(tmp_path / "provider.py", [response])
    engine = ScriptedEngine([True])
    outcome = author_rule(
        workspace,
        _provider(ProviderConfig((sys.executable, str(provider)), 2, "configured"), tmp_path),
        engine,
        statement="Never call print in library code",
        discovery_id=None,
        examples_path=_examples(tmp_path / "examples.yml"),
        rule_id="no-print",
        clock=lambda: "2026-08-01T12:00:00Z",
    )
    artifact = json.loads((outcome.path / "artifact.json").read_text(encoding="utf-8"))
    assert artifact["status"] == "ready-for-review"
    assert artifact["provider"] == {"name": "scripted", "model": "recording-v1"}
    assert artifact["engine"] == {"name": "ast-grep", "version": "0.45.0"}
    assert artifact["attempts"][0]["validation"]["passed"] is True
    assert (outcome.path / "attempts/01/rule.yml").is_file()
    assert outcome.passed_examples == outcome.total_examples == 2


def test_invalid_provider_output_is_retained_and_never_ready(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    provider = _provider_script(tmp_path / "provider.py", ["not-json"])
    with pytest.raises(AuthoringError, match="failed after 1 attempts"):
        author_rule(
            workspace,
            _provider(ProviderConfig((sys.executable, str(provider)), 2, "scripted"), tmp_path),
            ScriptedEngine([]),
            statement="Never call print",
            discovery_id=None,
            examples_path=_examples(tmp_path / "examples.yml"),
            rule_id="no-print",
            max_attempts=1,
            clock=lambda: "2026-08-01T12:00:00Z",
        )
    artifact = json.loads(
        (workspace.candidates_dir / "no-print/artifact.json").read_text(encoding="utf-8")
    )
    assert artifact["status"] == "failed"
    assert artifact["attempts"][0]["provider_error"] == "provider returned invalid JSON"
    with pytest.raises(WorkspaceError, match="only a passing candidate"):
        approve_rule(workspace, "no-print")


def test_provider_timeout_is_clear_and_bounded(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    provider = tmp_path / "provider.py"
    provider.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    with pytest.raises(AuthoringError):
        author_rule(
            workspace,
            _provider(ProviderConfig((sys.executable, str(provider)), 0.1, "slow"), tmp_path),
            ScriptedEngine([]),
            statement="Never call print",
            discovery_id=None,
            examples_path=_examples(tmp_path / "examples.yml"),
            rule_id="no-print",
            max_attempts=1,
            clock=lambda: "2026-08-01T12:00:00Z",
        )
    artifact = json.loads(
        (workspace.candidates_dir / "no-print/artifact.json").read_text(encoding="utf-8")
    )
    assert artifact["attempts"][0]["provider_error"] == "provider timed out after 0.1 seconds"


def test_engine_failures_feed_repair_and_exhaust_at_bound(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    response = json.dumps(_response())
    provider = _provider_script(tmp_path / "provider.py", [response, response])
    engine = ScriptedEngine([False, False])
    with pytest.raises(AuthoringError, match="failed after 2 attempts"):
        author_rule(
            workspace,
            _provider(ProviderConfig((sys.executable, str(provider)), 2, "scripted"), tmp_path),
            engine,
            statement="Never call print",
            discovery_id=None,
            examples_path=_examples(tmp_path / "examples.yml"),
            rule_id="no-print",
            max_attempts=2,
            clock=lambda: "2026-08-01T12:00:00Z",
        )
    artifact = json.loads(
        (workspace.candidates_dir / "no-print/artifact.json").read_text(encoding="utf-8")
    )
    assert artifact["status"] == "failed"
    assert len(artifact["attempts"]) == 2
    assert all(not attempt["validation"]["passed"] for attempt in artifact["attempts"])


def test_discovery_must_be_approved_before_generation(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "AGENTS.md").write_text("# Rules\n- Never call print.\n", encoding="utf-8")
    item = discover(workspace, [Path("AGENTS.md")])[0]
    provider = _provider_script(tmp_path / "provider.py", [json.dumps(_response())])
    with pytest.raises(AuthoringError, match="reviewed and approved"):
        author_rule(
            workspace,
            _provider(ProviderConfig((sys.executable, str(provider)), 2, "scripted"), tmp_path),
            ScriptedEngine([True]),
            statement=None,
            discovery_id=item["id"],
            examples_path=_examples(tmp_path / "examples.yml"),
            rule_id="no-print",
        )


def test_approval_preserves_source_provenance_and_disable_is_reversible(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "AGENTS.md").write_text(
        "# Python\n\n- Never call print in library code.\n", encoding="utf-8"
    )
    item = discover(workspace, [Path("AGENTS.md")])[0]
    assert approve_rule(workspace, item["id"], clock=lambda: "2026-08-01T12:00:00Z") == "accepted-for-authoring"
    provider = _provider_script(tmp_path / "provider.py", [json.dumps(_response())])
    author_rule(
        workspace,
        _provider(ProviderConfig((sys.executable, str(provider)), 2, "scripted"), tmp_path),
        ScriptedEngine([True]),
        statement=None,
        discovery_id=item["id"],
        examples_path=_examples(tmp_path / "examples.yml"),
        rule_id="no-print",
        clock=lambda: "2026-08-01T12:00:00Z",
    )
    assert approve_rule(workspace, "no-print", clock=lambda: "2026-08-01T12:01:00Z") == "active"
    bundle = load_bundle("python-default@1", local_rules_dir=workspace.rules_dir)
    local = bundle.by_id()["no-print"]
    assert local.source_file == "AGENTS.md"
    assert local.source_line == 3
    assert local.source_section == "Python"
    assert bundle.extra_rule_dirs == (workspace.rules_dir / "no-print/engine",)
    assert disable_rule(workspace, "no-print", clock=lambda: "2026-08-01T12:02:00Z") == "disabled"
    assert "no-print" not in load_bundle(
        "python-default@1", local_rules_dir=workspace.rules_dir
    ).by_id()


def test_provider_json_key_order_is_normalized_in_artifacts(tmp_path: Path) -> None:
    response = _response()
    reversed_response = {
        "candidate": dict(reversed(list(response["candidate"].items()))),
        "provider": dict(reversed(list(response["provider"].items()))),
        "schema_version": 1,
    }
    rendered: list[str] = []
    for name, document in (("one", response), ("two", reversed_response)):
        root = tmp_path / name
        root.mkdir()
        workspace = _workspace(root)
        provider = _provider_script(root / "provider.py", [json.dumps(document)])
        outcome = author_rule(
            workspace,
            _provider(ProviderConfig((sys.executable, str(provider)), 2, "scripted"), root),
            ScriptedEngine([True]),
            statement="Never call print",
            discovery_id=None,
            examples_path=_examples(root / "examples.yml"),
            rule_id="no-print",
            clock=lambda: "2026-08-01T12:00:00Z",
        )
        rendered.append((outcome.path / "artifact.json").read_text(encoding="utf-8"))
    assert rendered[0] == rendered[1]
