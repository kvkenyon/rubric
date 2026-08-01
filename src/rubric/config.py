"""Loading and validation for the public ``rubric.toml`` contract."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from rubric.errors import ConfigurationError
from rubric.models import ProviderConfig, RubricConfig

CONFIG_SCHEMA_VERSION = 2
SUPPORTED_CONFIG_SCHEMA_VERSIONS = frozenset({1, 2})
DEFAULT_BUNDLE = "python-default@1"


def _string_list(document: dict[str, Any], key: str) -> tuple[str, ...]:
    value = document.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigurationError(f"'{key}' must be an array of rule ID strings")
    if len(value) != len(set(value)):
        raise ConfigurationError(f"'{key}' contains duplicate rule IDs")
    return tuple(value)


def load_config(path: Path) -> RubricConfig:
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise ConfigurationError(f"configuration file not found: {path}") from exc
    except OSError as exc:
        raise ConfigurationError(f"cannot read configuration {path}: {exc}") from exc

    try:
        document = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"malformed configuration {path}: {exc}") from exc

    allowed = {"schema_version", "bundle", "include", "exclude", "local_rules", "provider"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise ConfigurationError(f"unknown configuration key(s): {', '.join(unknown)}")

    schema_version = document.get("schema_version")
    if isinstance(schema_version, bool) or schema_version not in SUPPORTED_CONFIG_SCHEMA_VERSIONS:
        raise ConfigurationError(
            f"unsupported configuration schema_version {schema_version!r}; "
            f"expected one of {sorted(SUPPORTED_CONFIG_SCHEMA_VERSIONS)}"
        )
    bundle = document.get("bundle", DEFAULT_BUNDLE)
    if not isinstance(bundle, str) or not bundle:
        raise ConfigurationError("'bundle' must be a non-empty string")
    include = _string_list(document, "include")
    exclude = _string_list(document, "exclude")
    overlap = sorted(set(include) & set(exclude))
    if overlap:
        raise ConfigurationError(f"rule IDs cannot be both included and excluded: {', '.join(overlap)}")
    local_rules: Path | None = None
    provider: ProviderConfig | None = None
    if schema_version == 1:
        forbidden = sorted(set(document) & {"local_rules", "provider"})
        if forbidden:
            raise ConfigurationError(
                f"configuration schema_version 1 does not support: {', '.join(forbidden)}; run 'rubric init' to migrate"
            )
    else:
        local_rules_value = document.get("local_rules", "rules")
        if not isinstance(local_rules_value, str) or not local_rules_value:
            raise ConfigurationError("'local_rules' must be a non-empty path string")
        local_rules = (path.parent / local_rules_value).resolve()
        provider_value = document.get("provider")
        if provider_value is not None:
            provider = _load_provider(provider_value)
    return RubricConfig(schema_version, bundle, include, exclude, local_rules, provider)


def _load_provider(value: Any) -> ProviderConfig:
    if not isinstance(value, dict):
        raise ConfigurationError("'provider' must be a table")
    allowed = {"argv", "timeout_seconds", "name"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ConfigurationError(f"unknown provider configuration key(s): {', '.join(unknown)}")
    argv = value.get("argv")
    if (
        not isinstance(argv, list)
        or not argv
        or any(not isinstance(item, str) or not item for item in argv)
    ):
        raise ConfigurationError("'provider.argv' must be a non-empty array of non-empty strings")
    timeout = value.get("timeout_seconds", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0.1 <= timeout <= 120:
        raise ConfigurationError("'provider.timeout_seconds' must be between 0.1 and 120")
    name = value.get("name", "command")
    if not isinstance(name, str) or not name:
        raise ConfigurationError("'provider.name' must be a non-empty string")
    return ProviderConfig(tuple(argv), float(timeout), name)
