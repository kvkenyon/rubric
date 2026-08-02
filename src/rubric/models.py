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
    source_file: str | None = None
    source_line: int | None = None
    source_section: str | None = None


@dataclass(frozen=True)
class RuleBundle:
    bundle_id: str
    schema_version: int
    root: Path
    engine_config: Path
    rules: tuple[RuleMetadata, ...]
    extra_rule_dirs: tuple[Path, ...] = ()

    def by_id(self) -> dict[str, RuleMetadata]:
        return {rule.rule_id: rule for rule in self.rules}


@dataclass(frozen=True)
class RubricConfig:
    schema_version: int
    bundle: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    local_rules: Path | None = None
    provider: "ProviderConfig | None" = None


@dataclass(frozen=True)
class ProviderConfig:
    argv: tuple[str, ...]
    timeout_seconds: float
    name: str


@dataclass(frozen=True)
class RuleExample:
    name: str
    code: str


@dataclass(frozen=True)
class RuleTestRequest:
    rule_id: str
    rule_document: dict[str, Any]
    positive: tuple[RuleExample, ...]
    negative: tuple[RuleExample, ...]


@dataclass(frozen=True)
class RuleTestResult:
    passed: bool
    passed_examples: int
    total_examples: int
    diagnostics: tuple[str, ...]
    engine: str
    engine_version: str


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
    source_file: str | None = None
    source_line: int | None = None
    source_section: str | None = None

    def sort_key(self) -> tuple[str, int, int, str, str]:
        return (self.file, self.line, self.column, self.rule_id, self.message)

    def to_dict(self) -> dict[str, Any]:
        document: dict[str, Any] = {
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
        if self.source_file is not None:
            document["source"] = {
                "file": self.source_file,
                "line": self.source_line,
                "section": self.source_section,
            }
        return document
