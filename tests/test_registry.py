from pathlib import Path

import pytest

from rubric.errors import RegistryError
from rubric.registry import load_bundle


def test_loads_versioned_registry_and_limitations() -> None:
    bundle = load_bundle("python-default@1")
    assert bundle.schema_version == 1
    assert len(bundle.rules) == 6
    pathlib_rule = bundle.by_id()["use-pathlib-not-os-path"]
    assert pathlib_rule.house_rule == "Prefer pathlib to os.path."
    assert pathlib_rule.engine_limitation is not None
    assert "no alias/name resolution" in pathlib_rule.engine_limitation


def test_unknown_bundle_is_rejected() -> None:
    with pytest.raises(RegistryError, match="unknown rule bundle"):
        load_bundle("future@9")


def test_registry_requires_engine_config(tmp_path: Path) -> None:
    (tmp_path / "registry.toml").write_text(
        """schema_version = 1
bundle = "python-default@1"
[[rules]]
id = "demo"
severity = "warning"
message = "message"
house_rule = "rule"
remediation = "fix"
""",
        encoding="utf-8",
    )
    with pytest.raises(RegistryError, match="engine configuration not found"):
        load_bundle("python-default@1", tmp_path)


def test_configured_local_registry_must_exist(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="local rules directory not found"):
        load_bundle("python-default@1", local_rules_dir=tmp_path / "missing")
