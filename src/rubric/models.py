"""Engine-neutral typed domain models."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    HINT = "hint"


@dataclass(frozen=True)
class RuleMetadata:
    rule_id: str
    severity: Severity
    message: str
    house_rule: str
    remediation: str
    engine_limitation: str | None = None


@dataclass(frozen=True)
class RuleBundle:
    bundle_id: str
    schema_version: int
    root: Path
    engine_config: Path
    rules: tuple[RuleMetadata, ...]

    def by_id(self) -> dict[str, RuleMetadata]:
        return {rule.rule_id: rule for rule in self.rules}


@dataclass(frozen=True)
class RubricConfig:
    schema_version: int
    bundle: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]


@dataclass(frozen=True)
class EngineMatch:
    rule_id: str
    severity: Severity
    file: str
    line: int
    column: int
    message: str


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    file: str
    line: int
    column: int
    message: str
    house_rule: str
    remediation: str
    engine_limitation: str | None

    def sort_key(self) -> tuple[str, int, int, str, str]:
        return (self.file, self.line, self.column, self.rule_id, self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "message": self.message,
            "house_rule": self.house_rule,
            "remediation": self.remediation,
            "engine_limitation": self.engine_limitation,
        }
