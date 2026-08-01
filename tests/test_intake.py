import json
from pathlib import Path

from rubric.intake import discover
from rubric.workspace import initialize_workspace


def test_discovery_is_stably_ordered_and_retains_exact_provenance(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path)[0]
    (tmp_path / "Z.md").write_text("# Zed\n- Always use pathlib.\n", encoding="utf-8")
    (tmp_path / "A.md").write_text(
        "# Engineering\n\n## HTTP\n- Never call `requests.get()` without a timeout.\n",
        encoding="utf-8",
    )
    first = discover(workspace, [Path("Z.md"), Path("A.md")])
    rendered_first = workspace.discoveries_path.read_text(encoding="utf-8")
    second = discover(workspace, [Path("A.md"), Path("Z.md")])
    assert [item["source"]["file"] for item in first] == ["A.md", "Z.md"]
    assert first == second
    assert rendered_first == workspace.discoveries_path.read_text(encoding="utf-8")
    item = first[0]
    assert item["source"] == {
        "file": "A.md",
        "line": 4,
        "end_line": 4,
        "section": "Engineering > HTTP",
        "raw": "- Never call `requests.get()` without a timeout.",
    }
    assert item["classification"] == "likely-static"
    assert item["review_status"] == "pending"
    assert json.loads(rendered_first)["schema_version"] == 1


def test_classifier_separates_process_security_product_and_advisory(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path)[0]
    (tmp_path / "RULES.md").write_text(
        """# Rules
- Always run tests before commit.
- Never put credentials in documentation.
- Always prioritize the product roadmap.
- Prefer clear designs.
""",
        encoding="utf-8",
    )
    items = discover(workspace, [Path("RULES.md")])
    assert [item["classification"] for item in items] == [
        "process",
        "security",
        "product",
        "advisory",
    ]


def test_commonmark_structure_handles_multiline_items_and_skips_fenced_code(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path)[0]
    (tmp_path / "RULES.md").write_text(
        """# HTTP

- Never call requests
  without a timeout.

```text
- Never treat this example as a rule.
```
""",
        encoding="utf-8",
    )
    items = discover(workspace, [Path("RULES.md")])
    assert len(items) == 1
    assert items[0]["statement"] == "Never call requests\nwithout a timeout."
    assert items[0]["source"]["line"] == 3
    assert items[0]["source"]["end_line"] == 4
    assert items[0]["source"]["raw"] == "- Never call requests\n  without a timeout."
