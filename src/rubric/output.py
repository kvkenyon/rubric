"""Stable text and JSON renderers."""

from __future__ import annotations

import json
from typing import Any, Sequence

from rubric._version import __version__
from rubric.models import Finding

OUTPUT_SCHEMA_VERSION = "1.0"


def _document(status: str, findings: Sequence[Finding], errors: Sequence[str]) -> dict[str, Any]:
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "tool": {"name": "rubric", "version": __version__},
        "status": status,
        "findings": [finding.to_dict() for finding in findings],
        "errors": list(errors),
    }


def render_json(status: str, findings: Sequence[Finding] = (), errors: Sequence[str] = ()) -> str:
    return json.dumps(_document(status, findings, errors), indent=2, sort_keys=True) + "\n"


def render_text(findings: Sequence[Finding]) -> str:
    if not findings:
        return "Rubric: no violations.\n"
    blocks: list[str] = []
    for finding in findings:
        lines = [
            f"{finding.file}:{finding.line}:{finding.column}: "
            f"{finding.severity.value} [{finding.rule_id}] {finding.message}",
            f"  House rule: {finding.house_rule}",
            f"  Remediation: {finding.remediation}",
        ]
        if finding.engine_limitation is not None:
            lines.append(f"  Engine limitation: {finding.engine_limitation}")
        if finding.source_file is not None:
            location = finding.source_file
            if finding.source_line is not None:
                location += f":{finding.source_line}"
            if finding.source_section:
                location += f" ({finding.source_section})"
            lines.append(f"  Source: {location}")
        blocks.append("\n".join(lines))
    noun = "violation" if len(findings) == 1 else "violations"
    return "\n\n".join(blocks) + f"\n\nRubric: {len(findings)} {noun}.\n"


def render_error_text(message: str) -> str:
    return f"rubric: error: {message}\n"
