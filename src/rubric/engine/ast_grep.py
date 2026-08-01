"""Typed subprocess adapter for ast-grep 0.45.x."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rubric.engine.protocol import EngineStatus, EngineStatusKind
from rubric.errors import EngineError, EngineNotFoundError
from rubric.models import EngineMatch, RuleBundle, Severity

SUPPORTED_MAJOR = 0
SUPPORTED_MINOR = 45
_VERSION_PATTERN = re.compile(r"^ast-grep\s+(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def parse_version(output: str) -> tuple[int, int, int] | None:
    match = _VERSION_PATTERN.fullmatch(output.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def is_supported(version: tuple[int, int, int]) -> bool:
    return version[:2] == (SUPPORTED_MAJOR, SUPPORTED_MINOR)


class AstGrepEngine:
    """All ast-grep-specific process and result details live here."""

    name = "ast-grep"

    def __init__(
        self,
        executable: str = "ast-grep",
        *,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self.executable = executable
        self.environment = dict(environment) if environment is not None else None

    def _run(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        environment = None
        if self.environment is not None:
            environment = dict(os.environ)
            environment.update(self.environment)
        try:
            return subprocess.run(
                [self.executable, *arguments],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
            )
        except FileNotFoundError as exc:
            raise EngineNotFoundError(f"ast-grep executable not found: {self.executable}") from exc
        except OSError as exc:
            raise EngineError(f"failed to start ast-grep: {exc}") from exc

    def doctor(self) -> EngineStatus:
        try:
            process = self._run(["--version"])
        except EngineNotFoundError:
            return EngineStatus(
                EngineStatusKind.MISSING,
                self.name,
                None,
                f"ast-grep is missing (looked for '{self.executable}')",
            )
        except EngineError as exc:
            return EngineStatus(EngineStatusKind.ERROR, self.name, None, str(exc))
        if process.returncode != 0:
            detail = process.stderr.strip() or process.stdout.strip() or f"exit {process.returncode}"
            return EngineStatus(
                EngineStatusKind.ERROR,
                self.name,
                None,
                f"ast-grep version check failed: {detail}",
            )
        version = parse_version(process.stdout)
        if version is None:
            return EngineStatus(
                EngineStatusKind.UNSUPPORTED,
                self.name,
                None,
                f"unrecognized ast-grep version output: {process.stdout.strip()!r}",
            )
        rendered = ".".join(str(part) for part in version)
        if not is_supported(version):
            return EngineStatus(
                EngineStatusKind.UNSUPPORTED,
                self.name,
                rendered,
                f"ast-grep {rendered} is unsupported; Rubric 0.1 supports 0.45.x",
            )
        return EngineStatus(
            EngineStatusKind.USABLE,
            self.name,
            rendered,
            f"ast-grep {rendered} is usable (supported: 0.45.x)",
        )

    def scan(
        self,
        paths: Sequence[Path],
        bundle: RuleBundle,
        enabled_rule_ids: frozenset[str],
    ) -> list[EngineMatch]:
        status = self.doctor()
        if status.kind is not EngineStatusKind.USABLE:
            raise EngineError(status.message)
        arguments = [
            "scan",
            "--config",
            str(bundle.engine_config),
            "--json=compact",
            "--color",
            "never",
            "--threads",
            "1",
        ]
        all_ids = frozenset(rule.rule_id for rule in bundle.rules)
        if enabled_rule_ids != all_ids:
            if not enabled_rule_ids:
                return []
            escaped = "|".join(re.escape(rule_id) for rule_id in sorted(enabled_rule_ids))
            arguments.extend(["--filter", f"^(?:{escaped})$"])
        arguments.extend(str(path) for path in paths)
        process = self._run(arguments)
        # ast-grep exits 1 when a successful scan contains error-severity
        # diagnostics. Other nonzero statuses are engine/runtime failures.
        if process.returncode not in (0, 1):
            detail = process.stderr.strip() or process.stdout.strip() or f"exit {process.returncode}"
            raise EngineError(f"ast-grep scan failed: {detail}")
        try:
            payload = json.loads(process.stdout)
        except json.JSONDecodeError as exc:
            raise EngineError(f"ast-grep returned invalid JSON: {exc}") from exc
        if not isinstance(payload, list):
            raise EngineError("ast-grep returned invalid JSON: expected an array")
        return [self._normalize_match(item) for item in payload]

    @staticmethod
    def _normalize_match(item: Any) -> EngineMatch:
        try:
            if not isinstance(item, dict):
                raise TypeError("match is not an object")
            start = item["range"]["start"]
            severity = Severity(item["severity"])
            return EngineMatch(
                rule_id=str(item["ruleId"]),
                severity=severity,
                file=Path(str(item["file"])).as_posix(),
                line=int(start["line"]) + 1,
                column=int(start["column"]) + 1,
                message=str(item["message"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise EngineError(f"ast-grep returned an invalid match object: {exc}") from exc
