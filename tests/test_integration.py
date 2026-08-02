from rubric.integration import apply_integrations, plan_integrations


def test_integration_is_preview_first_apply_only_and_idempotent(tmp_path) -> None:
    preview = plan_integrations(tmp_path, "all")
    assert [change.action for change in preview] == ["create", "create"]
    assert not (tmp_path / ".pre-commit-config.yaml").exists()
    assert not (tmp_path / ".github/workflows/rubric.yml").exists()
    apply_integrations(preview)
    before = [change.path.read_bytes() for change in preview]
    repeated = plan_integrations(tmp_path, "all")
    assert [change.action for change in repeated] == ["unchanged", "unchanged"]
    apply_integrations(repeated)
    assert [change.path.read_bytes() for change in repeated] == before


def test_precommit_apply_preserves_existing_content(tmp_path) -> None:
    path = tmp_path / ".pre-commit-config.yaml"
    path.write_text(
        "repos:\n  - repo: https://example.test/hooks\ndefault_stages: [pre-commit]\n",
        encoding="utf-8",
    )
    apply_integrations(plan_integrations(tmp_path, "pre-commit"))
    rendered = path.read_text(encoding="utf-8")
    assert "https://example.test/hooks" in rendered
    assert "rubric check --staged" in rendered
    assert rendered.index("rubric check --staged") < rendered.index("default_stages:")
