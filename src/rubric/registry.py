"""Load and validate immutable rule bundles shipped in the package."""

from __future__ import annotations

import json
import tomllib
from importlib.resources import files
from pathlib import Path
from typing import Any

from rubric.errors import RegistryError
from rubric.models import RuleBundle, RuleMetadata, Severity

REGISTRY_SCHEMA_VERSION = 1


def bundled_registry_root() -> Path:
    return Path(str(files("rubric").joinpath("bundles", "python-default-v1")))


def load_bundle(
    bundle_id: str,
    root: Path | None = None,
    local_rules_dir: Path | None = None,
) -> RuleBundle:
    if bundle_id != "python-default@1":
        raise RegistryError(f"unknown rule bundle: {bundle_id}")
    bundle_root = root or bundled_registry_root()
    registry_path = bundle_root / "registry.toml"
    try:
        document = tomllib.loads(registry_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RegistryError(f"bundle registry not found: {registry_path}") from exc
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"cannot load bundle registry {registry_path}: {exc}") from exc

    schema_version = document.get("schema_version")
    actual_id = document.get("bundle")
    if isinstance(schema_version, bool) or schema_version != REGISTRY_SCHEMA_VERSION:
        raise RegistryError(
            f"unsupported bundle schema_version {schema_version!r}; expected {REGISTRY_SCHEMA_VERSION}"
        )
    if actual_id != bundle_id:
        raise RegistryError(f"bundle identity mismatch: expected {bundle_id}, found {actual_id!r}")
    raw_rules = document.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise RegistryError("bundle must declare at least one [[rules]] entry")
    rules = tuple(_load_rule(value) for value in raw_rules)
    identifiers = [rule.rule_id for rule in rules]
    if len(identifiers) != len(set(identifiers)):
        raise RegistryError("bundle contains duplicate rule IDs")
    engine_config = bundle_root / "sgconfig.yml"
    if not engine_config.is_file():
        raise RegistryError(f"bundle engine configuration not found: {engine_config}")
    missing = [rule_id for rule_id in identifiers if not (bundle_root / "rules" / f"{rule_id}.yml").is_file()]
    if missing:
        raise RegistryError(f"bundle rule file(s) missing: {', '.join(sorted(missing))}")
    extra_rule_dirs: list[Path] = []
    if local_rules_dir is not None and not local_rules_dir.is_dir():
        raise RegistryError(f"local rules directory not found: {local_rules_dir}")
    if local_rules_dir is not None:
        local_rules, extra_rule_dirs = _load_local_rules(local_rules_dir)
        duplicates = sorted(set(identifiers) & {rule.rule_id for rule in local_rules})
        if duplicates:
            raise RegistryError(f"local rule ID(s) conflict with bundled rules: {', '.join(duplicates)}")
        rules = tuple(sorted((*rules, *local_rules), key=lambda rule: rule.rule_id))
    return RuleBundle(
        actual_id,
        schema_version,
        bundle_root,
        engine_config,
        rules,
        tuple(extra_rule_dirs),
    )


def _load_local_rules(root: Path) -> tuple[list[RuleMetadata], list[Path]]:
    rules: list[RuleMetadata] = []
    rule_dirs: list[Path] = []
    for directory in sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name):
        artifact_path = directory / "artifact.json"
        try:
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise RegistryError(f"local rule artifact not found: {artifact_path}") from exc
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError(f"cannot load local rule artifact {artifact_path}: {exc}") from exc
        if (
            not isinstance(artifact, dict)
            or isinstance(artifact.get("schema_version"), bool)
            or artifact.get("schema_version") != 1
        ):
            raise RegistryError(f"invalid local rule artifact: {artifact_path}")
        status = artifact.get("status")
        if status == "disabled":
            continue
        if status != "active":
            raise RegistryError(f"local registry rule {directory.name} has invalid status {status!r}")
        candidate = artifact.get("candidate")
        statement = artifact.get("statement")
        if not isinstance(candidate, dict) or not isinstance(statement, dict):
            raise RegistryError(f"invalid local rule metadata: {artifact_path}")
        source = statement.get("source")
        if source is not None and not isinstance(source, dict):
            raise RegistryError(f"invalid local rule provenance: {artifact_path}")
        rule_file = directory / "engine" / "rule.yml"
        if not rule_file.is_file():
            raise RegistryError(f"local rule file not found: {rule_file}")
        rule_id = _artifact_string(candidate, "id", artifact_path)
        if directory.name != rule_id:
            raise RegistryError(
                f"local rule directory mismatch: expected {rule_id}, found {directory.name}"
            )
        try:
            severity = Severity(_artifact_string(candidate, "severity", artifact_path))
        except ValueError as exc:
            raise RegistryError(f"invalid local rule severity in {artifact_path}") from exc
        source_line = source.get("line") if source else None
        if source_line is not None and (isinstance(source_line, bool) or not isinstance(source_line, int)):
            raise RegistryError(f"invalid local rule source line in {artifact_path}")
        rules.append(
            RuleMetadata(
                rule_id=rule_id,
                severity=severity,
                message=_artifact_string(candidate, "message", artifact_path),
                house_rule=_artifact_string(statement, "text", artifact_path),
                remediation=_artifact_string(candidate, "remediation", artifact_path),
                engine_limitation=_optional_artifact_string(candidate, "engine_limitation", artifact_path),
                source_file=(
                    _artifact_string(source, "file", artifact_path) if source is not None else None
                ),
                source_line=source_line,
                source_section=(
                    _optional_artifact_string(source, "section", artifact_path)
                    if source is not None
                    else None
                ),
            )
        )
        rule_dirs.append(directory / "engine")
    identifiers = [rule.rule_id for rule in rules]
    if len(identifiers) != len(set(identifiers)):
        raise RegistryError("local registry contains duplicate rule IDs")
    return rules, rule_dirs


def _artifact_string(document: dict[str, Any], key: str, path: Path) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise RegistryError(f"local rule '{key}' must be a non-empty string in {path}")
    return value


def _optional_artifact_string(document: dict[str, Any], key: str, path: Path) -> str | None:
    value = document.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise RegistryError(f"local rule '{key}' must be a non-empty string when set in {path}")
    return value


def _required_string(value: dict[str, Any], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str) or not result:
        raise RegistryError(f"rule metadata '{key}' must be a non-empty string")
    return result


def _load_rule(value: Any) -> RuleMetadata:
    if not isinstance(value, dict):
        raise RegistryError("each [[rules]] entry must be a table")
    allowed = {"id", "severity", "message", "house_rule", "remediation", "engine_limitation"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise RegistryError(f"unknown rule metadata key(s): {', '.join(unknown)}")
    try:
        severity = Severity(_required_string(value, "severity"))
    except ValueError as exc:
        raise RegistryError(f"invalid rule severity: {value.get('severity')!r}") from exc
    limitation = value.get("engine_limitation")
    if limitation is not None and (not isinstance(limitation, str) or not limitation):
        raise RegistryError("rule metadata 'engine_limitation' must be a non-empty string when declared")
    return RuleMetadata(
        rule_id=_required_string(value, "id"),
        severity=severity,
        message=_required_string(value, "message"),
        house_rule=_required_string(value, "house_rule"),
        remediation=_required_string(value, "remediation"),
        engine_limitation=limitation,
    )
