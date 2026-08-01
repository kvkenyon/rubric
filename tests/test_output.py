import json

from rubric.models import Finding, Severity
from rubric.output import render_json, render_text


def finding(file: str = "src/example.py", line: int = 3) -> Finding:
    return Finding(
        rule_id="use-pathlib-not-os-path",
        severity=Severity.WARNING,
        file=file,
        line=line,
        column=5,
        message="Use pathlib instead of os.path",
        house_rule="Prefer pathlib to os.path.",
        remediation="Use pathlib.Path.",
        engine_limitation="No alias/name resolution.",
    )


def test_text_is_concise_actionable_and_stable() -> None:
    assert render_text([finding()]) == (
        "src/example.py:3:5: warning [use-pathlib-not-os-path] Use pathlib instead of os.path\n"
        "  House rule: Prefer pathlib to os.path.\n"
        "  Remediation: Use pathlib.Path.\n"
        "  Engine limitation: No alias/name resolution.\n\n"
        "Rubric: 1 violation.\n"
    )
    assert render_text([]) == "Rubric: no violations.\n"


def test_json_has_stable_schema_and_required_finding_fields() -> None:
    rendered = render_json("violations", [finding()])
    assert rendered == render_json("violations", [finding()])
    document = json.loads(rendered)
    assert document["schema_version"] == "1.0"
    assert document["status"] == "violations"
    assert document["errors"] == []
    assert set(document["findings"][0]) == {
        "rule_id",
        "severity",
        "file",
        "line",
        "column",
        "message",
        "house_rule",
        "remediation",
        "engine_limitation",
    }
