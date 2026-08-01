"""Load and validate immutable rule bundles shipped in the package."""

from __future__ import annotations

import tomllib
from importlib.resources import files
from pathlib import Path
from typing import Any

from rubric.errors import RegistryError
from rubric.models import RuleBundle, RuleMetadata, Severity

REGISTRY_SCHEMA_VERSION = 1


def bundled_registry_root() -> Path:
    return Path(str(files("rubric").joinpath("bundles", "python-default-v1")))


def load_bundle(bundle_id: str, root: Path | None = None) -> RuleBundle:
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
    if schema_version != REGISTRY_SCHEMA_VERSION:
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
    return RuleBundle(actual_id, schema_version, bundle_root, engine_config, rules)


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
