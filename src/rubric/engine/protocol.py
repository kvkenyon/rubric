"""The engine-neutral contract used by the application layer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol, Sequence

from rubric.models import EngineMatch, RuleBundle, RuleTestRequest, RuleTestResult


class EngineStatusKind(str, Enum):
    MISSING = "missing"
    UNSUPPORTED = "unsupported"
    USABLE = "usable"
    ERROR = "error"


@dataclass(frozen=True)
class EngineStatus:
    kind: EngineStatusKind
    engine: str
    version: str | None
    message: str


class Engine(Protocol):
    def doctor(self) -> EngineStatus:
        """Inspect engine availability without installing or changing anything."""

    def scan(
        self,
        paths: Sequence[Path],
        bundle: RuleBundle,
        enabled_rule_ids: frozenset[str],
    ) -> list[EngineMatch]:
        """Return normalized, engine-neutral matches."""

    def test_rule(self, request: RuleTestRequest) -> RuleTestResult:
        """Compile and test one proposed rule with declared examples."""
