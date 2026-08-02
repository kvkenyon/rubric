"""Typed subprocess adapter for ast-grep 0.45.x."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from rubric.engine.protocol import EngineStatus, EngineStatusKind
from rubric.errors import EngineError, EngineNotFoundError
from rubric.models import EngineMatch, RuleBundle, RuleTestRequest, RuleTestResult, Severity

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
                f"ast-grep {rendered} is unsupported; Rubric 0.2 supports 0.45.x",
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
        if not enabled_rule_ids:
            return []
        temporary: tempfile.TemporaryDirectory[str] | None = None
        engine_config = bundle.engine_config
        if bundle.extra_rule_dirs:
            temporary = tempfile.TemporaryDirectory(prefix="rubric-scan-")
            engine_config = Path(temporary.name) / "sgconfig.yml"
            rule_dirs = [bundle.root / "rules", *bundle.extra_rule_dirs]
            engine_config.write_text(
                yaml.safe_dump(
                    {"ruleDirs": [str(path.resolve()) for path in rule_dirs]},
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
        arguments = [
            "scan",
            "--config",
            str(engine_config),
            "--json=compact",
            "--color",
            "never",
            "--threads",
            "1",
        ]
        all_ids = frozenset(rule.rule_id for rule in bundle.rules)
        if enabled_rule_ids != all_ids:
            escaped = "|".join(re.escape(rule_id) for rule_id in sorted(enabled_rule_ids))
            arguments.extend(["--filter", f"^(?:{escaped})$"])
        arguments.extend(str(path) for path in paths)
        try:
            process = self._run(arguments)
        finally:
            if temporary is not None:
                temporary.cleanup()
        # ast-grep exits 1 when a successful scan contains error-severity
        # diagnostics. Other nonzero statuses are engine/runtime failures.
        if process.returncode not in (0, 1):
            detail = process.stderr.strip() or process.stdout.strip() or f"exit {process.returncode}"
            if temporary is not None:
                for rendered_root in {temporary.name, str(Path(temporary.name).resolve())}:
                    detail = detail.replace(rendered_root, "<local-registry>")
            raise EngineError(f"ast-grep scan failed: {detail}")
        try:
            payload = json.loads(process.stdout)
        except json.JSONDecodeError as exc:
            raise EngineError(f"ast-grep returned invalid JSON: {exc}") from exc
        if not isinstance(payload, list):
            raise EngineError("ast-grep returned invalid JSON: expected an array")
        return [self._normalize_match(item) for item in payload]

    def test_rule(self, request: RuleTestRequest) -> RuleTestResult:
        status = self.doctor()
        if status.kind is not EngineStatusKind.USABLE or status.version is None:
            raise EngineError(status.message)
        with tempfile.TemporaryDirectory(prefix="rubric-author-") as directory:
            root = Path(directory)
            rules = root / "rules"
            tests = root / "rule-tests"
            rules.mkdir()
            tests.mkdir()
            (rules / f"{request.rule_id}.yml").write_text(
                yaml.safe_dump(request.rule_document, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            (tests / f"{request.rule_id}-test.yml").write_text(
                yaml.safe_dump(
                    {
                        "id": request.rule_id,
                        "valid": [example.code for example in request.positive],
                        "invalid": [example.code for example in request.negative],
                    },
                    sort_keys=False,
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            config = root / "sgconfig.yml"
            config.write_text(
                yaml.safe_dump(
                    {
                        "ruleDirs": ["rules"],
                        "testConfigs": [{"testDir": "rule-tests"}],
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            process = self._run(
                [
                    "test",
                    "--config",
                    str(config),
                    "--skip-snapshot-tests",
                    "--color",
                    "never",
                ]
            )
            diagnostics = self._test_diagnostics(process, root)
        total = len(request.positive) + len(request.negative)
        passed = process.returncode == 0
        passed_examples = total if passed else self._passed_example_count(diagnostics, total)
        return RuleTestResult(
            passed=passed,
            passed_examples=passed_examples,
            total_examples=total,
            diagnostics=diagnostics,
            engine=self.name,
            engine_version=status.version,
        )

    @staticmethod
    def _test_diagnostics(process: subprocess.CompletedProcess[str], root: Path) -> tuple[str, ...]:
        combined = "\n".join(part.strip() for part in (process.stdout, process.stderr) if part.strip())
        for rendered_root in {str(root), str(root.resolve())}:
            combined = combined.replace(rendered_root, "<candidate>")
        lines = [line.rstrip() for line in combined.splitlines() if line.strip()]
        if not lines and process.returncode != 0:
            lines = [f"ast-grep test exited with status {process.returncode}"]
        rendered: list[str] = []
        size = 0
        for line in lines[:80]:
            remaining = 12_000 - size
            if remaining <= 0:
                break
            clipped = line[:remaining]
            rendered.append(clipped)
            size += len(clipped)
        return tuple(rendered)

    @staticmethod
    def _passed_example_count(diagnostics: tuple[str, ...], total: int) -> int:
        count = 0
        for line in diagnostics:
            match = re.match(r"^(?:PASS|FAIL)\s+\S+\s+([.A-Z]+)\s*$", line)
            if match is not None:
                count += match.group(1).count(".")
        return min(count, total)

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
