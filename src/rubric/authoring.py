"""Natural-language rule authoring and the bounded compile/test/repair loop."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from rubric.engine.protocol import Engine
from rubric.errors import AuthoringError, EngineError, ProviderError, WorkspaceError
from rubric.intake import find_discovery
from rubric.models import RuleExample, RuleTestRequest
from rubric.provider import MAX_PROVIDER_INPUT_BYTES, Provider
from rubric.workspace import Clock, Workspace, atomic_write_text, utc_now, write_json

AUTHORING_SCHEMA_VERSION = 1
MAX_ATTEMPTS = 5
_RULE_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
MAX_STATEMENT_BYTES = 8 * 1024
MAX_CONTEXT_BYTES = 32 * 1024
MAX_EXAMPLE_CODE_BYTES = 160 * 1024


@dataclass(frozen=True)
class ExampleSet:
    positive: tuple[RuleExample, ...]
    negative: tuple[RuleExample, ...]
    severity: str
    remediation: str
    context: str | None


@dataclass(frozen=True)
class AuthoringOutcome:
    rule_id: str
    path: Path
    attempts: int
    passed_examples: int
    total_examples: int


Progress = Callable[[str], None]


def _example(value: Any, index: int, kind: str) -> RuleExample:
    if isinstance(value, str):
        name, code = f"{kind}-{index}", value
    elif isinstance(value, dict):
        unknown = sorted(set(value) - {"name", "code"})
        if unknown:
            raise AuthoringError(f"unknown {kind} example key(s): {', '.join(unknown)}")
        name, code = value.get("name", f"{kind}-{index}"), value.get("code")
    else:
        raise AuthoringError(f"{kind} example {index} must be a string or table")
    if not isinstance(name, str) or not name:
        raise AuthoringError(f"{kind} example {index} name must be a non-empty string")
    if not isinstance(code, str) or not code.strip():
        raise AuthoringError(f"{kind} example {index} code must be a non-empty string")
    return RuleExample(name, code)


def load_examples(path: Path) -> ExampleSet:
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise AuthoringError(f"examples file not found: {path}") from exc
    except OSError as exc:
        raise AuthoringError(f"cannot load examples {path}: {exc}") from exc
    if len(raw) > MAX_PROVIDER_INPUT_BYTES:
        raise AuthoringError(
            f"examples file exceeds the {MAX_PROVIDER_INPUT_BYTES}-byte authoring safety limit"
        )
    try:
        document = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise AuthoringError(f"cannot load examples {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise AuthoringError("examples document must be a mapping")
    allowed = {"positive", "negative", "severity", "remediation", "context"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise AuthoringError(f"unknown examples key(s): {', '.join(unknown)}")
    positive_value = document.get("positive")
    negative_value = document.get("negative")
    if not isinstance(positive_value, list) or not positive_value:
        raise AuthoringError("examples must declare at least one positive case")
    if not isinstance(negative_value, list) or not negative_value:
        raise AuthoringError("examples must declare at least one negative case")
    if len(positive_value) + len(negative_value) > 100:
        raise AuthoringError("examples may contain at most 100 cases")
    positive = tuple(_example(value, index, "positive") for index, value in enumerate(positive_value, 1))
    negative = tuple(_example(value, index, "negative") for index, value in enumerate(negative_value, 1))
    total_code_bytes = sum(
        len(example.code.encode("utf-8")) for example in (*positive, *negative)
    )
    if total_code_bytes > MAX_EXAMPLE_CODE_BYTES:
        raise AuthoringError(
            f"declared example code exceeds the {MAX_EXAMPLE_CODE_BYTES}-byte safety limit"
        )
    severity = document.get("severity", "warning")
    if severity not in {"error", "warning", "info", "hint"}:
        raise AuthoringError("severity must be one of: error, warning, info, hint")
    remediation = document.get("remediation", "Rewrite the code to follow the house rule.")
    if not isinstance(remediation, str) or not remediation:
        raise AuthoringError("remediation must be a non-empty string")
    context = document.get("context")
    if context is not None and (not isinstance(context, str) or not context):
        raise AuthoringError("context must be a non-empty string when provided")
    if context is not None and len(context.encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise AuthoringError(f"context exceeds the {MAX_CONTEXT_BYTES}-byte safety limit")
    return ExampleSet(positive, negative, severity, remediation, context)


def _slug(statement: str) -> str:
    words = re.findall(r"[a-z0-9]+", statement.lower())
    rendered = "-".join(words[:8]).strip("-")
    return rendered[:64].rstrip("-") or "house-rule"


def _validate_rule_id(rule_id: str) -> None:
    if len(rule_id) > 80 or _RULE_ID.fullmatch(rule_id) is None:
        raise AuthoringError(
            "rule ID must be lowercase kebab-case, start with a letter, and be at most 80 characters"
        )


def _candidate_from_response(
    response: dict[str, Any],
    *,
    expected_id: str,
    severity: str,
    remediation: str,
    configured_provider: str,
) -> tuple[dict[str, Any], dict[str, str | None], dict[str, Any]]:
    allowed = {"schema_version", "provider", "candidate"}
    unknown = sorted(set(response) - allowed)
    if unknown:
        raise ProviderError(f"provider response has unknown key(s): {', '.join(unknown)}")
    if isinstance(response.get("schema_version"), bool) or response.get("schema_version") != 1:
        raise ProviderError("provider response schema_version must be 1")
    identity = response.get("provider", {})
    if not isinstance(identity, dict) or sorted(set(identity) - {"name", "model"}):
        raise ProviderError("provider identity must contain only optional name and model strings")
    provider_name = identity.get("name", configured_provider)
    model = identity.get("model")
    if not isinstance(provider_name, str) or not provider_name:
        raise ProviderError("provider name must be a non-empty string")
    if model is not None and (not isinstance(model, str) or not model):
        raise ProviderError("provider model must be a non-empty string when set")
    candidate = response.get("candidate")
    if not isinstance(candidate, dict):
        raise ProviderError("provider response candidate must be an object")
    allowed_candidate = {
        "id",
        "language",
        "severity",
        "message",
        "remediation",
        "engine_limitation",
        "rule",
    }
    candidate_unknown = sorted(set(candidate) - allowed_candidate)
    if candidate_unknown:
        raise ProviderError(f"provider candidate has unknown key(s): {', '.join(candidate_unknown)}")
    if candidate.get("id") != expected_id:
        raise ProviderError(f"provider candidate id must be {expected_id!r}")
    if str(candidate.get("language", "")).lower() != "python":
        raise ProviderError("provider candidate language must be Python")
    if candidate.get("severity") != severity:
        raise ProviderError(f"provider candidate severity must be {severity!r}")
    message = candidate.get("message")
    if not isinstance(message, str) or not message:
        raise ProviderError("provider candidate message must be a non-empty string")
    proposed_remediation = candidate.get("remediation", remediation)
    if not isinstance(proposed_remediation, str) or not proposed_remediation:
        raise ProviderError("provider candidate remediation must be a non-empty string")
    limitation = candidate.get("engine_limitation")
    if limitation is not None and (not isinstance(limitation, str) or not limitation):
        raise ProviderError("provider candidate engine_limitation must be a non-empty string when set")
    matcher = candidate.get("rule")
    if not isinstance(matcher, dict) or not matcher:
        raise ProviderError("provider candidate rule must be a non-empty ast-grep rule object")
    normalized = {
        "id": expected_id,
        "language": "Python",
        "severity": severity,
        "message": message,
        "remediation": proposed_remediation,
        "engine_limitation": limitation,
        "rule": matcher,
    }
    rule_document = {
        "id": expected_id,
        "language": "Python",
        "severity": severity,
        "message": message,
        "rule": matcher,
    }
    return normalized, {"name": provider_name, "model": model}, rule_document


def _examples_document(examples: ExampleSet) -> dict[str, Any]:
    return {
        "positive": [{"name": item.name, "code": item.code} for item in examples.positive],
        "negative": [{"name": item.name, "code": item.code} for item in examples.negative],
        "severity": examples.severity,
        "remediation": examples.remediation,
        "context": examples.context,
    }


def author_rule(
    workspace: Workspace,
    provider: Provider,
    engine: Engine,
    *,
    statement: str | None,
    discovery_id: str | None,
    examples_path: Path,
    rule_id: str | None = None,
    max_attempts: int = MAX_ATTEMPTS,
    clock: Clock = utc_now,
    progress: Progress = lambda _: None,
) -> AuthoringOutcome:
    if max_attempts < 1 or max_attempts > MAX_ATTEMPTS:
        raise AuthoringError(f"max attempts must be between 1 and {MAX_ATTEMPTS}")
    if (statement is None) == (discovery_id is None):
        raise AuthoringError("provide exactly one of a statement or --discovery")
    if discovery_id is not None:
        discovery = find_discovery(workspace, discovery_id)
        if discovery.get("review_status") != "accepted":
            raise AuthoringError(
                f"discovery {discovery_id} must be reviewed and approved before authoring"
            )
        statement = discovery.get("statement")
        source = discovery.get("source")
        if not isinstance(statement, str) or not isinstance(source, dict):
            raise WorkspaceError(f"invalid discovery record: {discovery_id}")
    else:
        assert statement is not None
        if not statement.strip():
            raise AuthoringError("house-rule statement must not be empty")
        statement = statement.strip()
        source = {"file": "<command-line>", "line": 1, "end_line": 1, "section": "rubric author"}

    if len(statement.encode("utf-8")) > MAX_STATEMENT_BYTES:
        raise AuthoringError(f"house-rule statement exceeds the {MAX_STATEMENT_BYTES}-byte safety limit")

    examples = load_examples(examples_path)
    identifier = rule_id or _slug(statement)
    _validate_rule_id(identifier)
    candidate_dir = workspace.candidates_dir / identifier
    if candidate_dir.exists():
        raise AuthoringError(f"candidate already exists; refusing to overwrite: {candidate_dir}")
    candidate_dir.mkdir(parents=True)
    (candidate_dir / "attempts").mkdir()
    created_at = clock()
    artifact: dict[str, Any] = {
        "schema_version": AUTHORING_SCHEMA_VERSION,
        "id": identifier,
        "status": "compiling",
        "statement": {"text": statement, "source": source},
        "language": "python",
        "provider": {"name": provider.name, "model": None},
        "engine": {"name": "ast-grep", "version": None},
        "created_at": created_at,
        "updated_at": created_at,
        "examples": _examples_document(examples),
        "attempts": [],
        "candidate": None,
    }
    write_json(candidate_dir / "artifact.json", artifact)
    feedback: dict[str, Any] | None = None
    progress("Planning rule…")
    for number in range(1, max_attempts + 1):
        started_at = clock()
        request = {
            "schema_version": 1,
            "task": "propose_ast_grep_rule",
            "attempt": number,
            "max_attempts": max_attempts,
            "rule_id": identifier,
            "statement": statement,
            "language": "python",
            "severity": examples.severity,
            "remediation": examples.remediation,
            "context": examples.context,
            "examples": _examples_document(examples),
            "feedback": feedback,
        }
        attempt: dict[str, Any] = {"number": number, "started_at": started_at}
        attempt_dir = candidate_dir / "attempts" / f"{number:02d}"
        attempt_dir.mkdir()
        try:
            response = provider.invoke(request)
            candidate, identity, rule_document = _candidate_from_response(
                response,
                expected_id=identifier,
                severity=examples.severity,
                remediation=examples.remediation,
                configured_provider=provider.name,
            )
            attempt["provider"] = identity
            attempt["candidate"] = candidate
            write_json(attempt_dir / "candidate.json", candidate)
            atomic_write_text(
                attempt_dir / "rule.yml",
                yaml.safe_dump(rule_document, sort_keys=False, allow_unicode=True),
            )
            result = engine.test_rule(
                RuleTestRequest(identifier, rule_document, examples.positive, examples.negative)
            )
            validation = {
                "passed": result.passed,
                "passed_examples": result.passed_examples,
                "total_examples": result.total_examples,
                "diagnostics": list(result.diagnostics),
                "engine": result.engine,
                "engine_version": result.engine_version,
            }
            attempt["validation"] = validation
            write_json(attempt_dir / "validation.json", validation)
            artifact["provider"] = identity
            artifact["engine"] = {"name": result.engine, "version": result.engine_version}
            artifact["candidate"] = candidate
            if result.passed:
                attempt["completed_at"] = clock()
                artifact["attempts"].append(attempt)
                artifact["status"] = "ready-for-review"
                artifact["updated_at"] = attempt["completed_at"]
                atomic_write_text(
                    candidate_dir / "rule.yml",
                    yaml.safe_dump(rule_document, sort_keys=False, allow_unicode=True),
                )
                write_json(candidate_dir / "examples.json", _examples_document(examples))
                write_json(candidate_dir / "artifact.json", artifact)
                progress(f"Testing examples… {result.passed_examples}/{result.total_examples} passed")
                return AuthoringOutcome(
                    identifier,
                    candidate_dir,
                    number,
                    result.passed_examples,
                    result.total_examples,
                )
            feedback = {
                "kind": "engine-test-failure",
                "engine": result.engine,
                "engine_version": result.engine_version,
                "diagnostics": list(result.diagnostics),
                "passed_examples": result.passed_examples,
                "total_examples": result.total_examples,
            }
            progress(f"Attempt {number}/{max_attempts} failed engine tests; requesting repair…")
        except EngineError as exc:
            attempt["engine_error"] = str(exc)
            attempt["completed_at"] = clock()
            artifact["attempts"].append(attempt)
            artifact["status"] = "failed"
            artifact["updated_at"] = attempt["completed_at"]
            write_json(candidate_dir / "artifact.json", artifact)
            raise
        except ProviderError as exc:
            attempt["provider_error"] = str(exc)
            feedback = {"kind": "provider-contract-failure", "message": str(exc)}
            progress(f"Attempt {number}/{max_attempts} failed provider contract; requesting repair…")
        attempt["completed_at"] = clock()
        artifact["attempts"].append(attempt)
        artifact["updated_at"] = attempt["completed_at"]
        write_json(candidate_dir / "artifact.json", artifact)

    artifact["status"] = "failed"
    artifact["updated_at"] = clock()
    write_json(candidate_dir / "artifact.json", artifact)
    raise AuthoringError(
        f"candidate {identifier} failed after {max_attempts} attempts; history retained at {candidate_dir}"
    )
