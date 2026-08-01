"""Loading and validation for the public ``rubric.toml`` contract."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from rubric.errors import ConfigurationError
from rubric.models import RubricConfig

CONFIG_SCHEMA_VERSION = 1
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

    allowed = {"schema_version", "bundle", "include", "exclude"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise ConfigurationError(f"unknown configuration key(s): {', '.join(unknown)}")

    schema_version = document.get("schema_version")
    if schema_version != CONFIG_SCHEMA_VERSION:
        raise ConfigurationError(
            f"unsupported configuration schema_version {schema_version!r}; expected {CONFIG_SCHEMA_VERSION}"
        )
    bundle = document.get("bundle", DEFAULT_BUNDLE)
    if not isinstance(bundle, str) or not bundle:
        raise ConfigurationError("'bundle' must be a non-empty string")
    include = _string_list(document, "include")
    exclude = _string_list(document, "exclude")
    overlap = sorted(set(include) & set(exclude))
    if overlap:
        raise ConfigurationError(f"rule IDs cannot be both included and excluded: {', '.join(overlap)}")
    return RubricConfig(schema_version, bundle, include, exclude)
