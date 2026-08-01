"""Engine-neutral orchestration for a Rubric check."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from rubric.engine.protocol import Engine
from rubric.errors import ConfigurationError, EngineError
from rubric.models import Finding, RubricConfig, RuleBundle


def select_rule_ids(config: RubricConfig, bundle: RuleBundle) -> frozenset[str]:
    available = frozenset(rule.rule_id for rule in bundle.rules)
    requested = frozenset(config.include) if config.include else available
    unknown = sorted((requested | frozenset(config.exclude)) - available)
    if unknown:
        raise ConfigurationError(f"configuration references unknown rule ID(s): {', '.join(unknown)}")
    return requested - frozenset(config.exclude)


def run_check(
    paths: Sequence[Path],
    config: RubricConfig,
    bundle: RuleBundle,
    engine: Engine,
) -> list[Finding]:
    if not paths:
        raise ConfigurationError("at least one path is required")
    missing = sorted(str(path) for path in paths if not path.exists())
    if missing:
        raise ConfigurationError(f"check path(s) not found: {', '.join(missing)}")
    enabled = select_rule_ids(config, bundle)
    metadata = bundle.by_id()
    findings: list[Finding] = []
    for match in engine.scan(paths, bundle, enabled):
        rule = metadata.get(match.rule_id)
        if rule is None:
            raise EngineError(f"engine reported unknown bundled rule ID: {match.rule_id}")
        findings.append(
            Finding(
                rule_id=match.rule_id,
                severity=match.severity,
                file=match.file,
                line=match.line,
                column=match.column,
                message=match.message,
                house_rule=rule.house_rule,
                remediation=rule.remediation,
                engine_limitation=rule.engine_limitation,
                source_file=rule.source_file,
                source_line=rule.source_line,
                source_section=rule.source_section,
            )
        )
    return sorted(findings, key=Finding.sort_key)
