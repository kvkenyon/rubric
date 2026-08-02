from pathlib import Path

from rubric.config import load_config
from rubric.workspace import initialize_workspace


def test_init_migrates_v1_configuration_without_overwriting_it(tmp_path: Path) -> None:
    legacy = tmp_path / "rubric.toml"
    original = 'schema_version = 1\nbundle = "python-default@1"\ninclude = ["no-print-in-library"]\nexclude = []\n'
    legacy.write_text(original, encoding="utf-8")
    workspace, changes = initialize_workspace(
        tmp_path,
        provider_argv=("agent", "--json"),
        provider_timeout=7,
    )
    assert legacy.read_text(encoding="utf-8") == original
    config = load_config(workspace.config_path)
    assert config.schema_version == 2
    assert config.include == ("no-print-in-library",)
    assert config.provider is not None
    assert config.provider.argv == ("agent", "--json")
    first_config = workspace.config_path.read_text(encoding="utf-8")
    _, repeated = initialize_workspace(tmp_path, provider_argv=("different",))
    assert workspace.config_path.read_text(encoding="utf-8") == first_config
    assert any("kept existing" in item for item in repeated)
    assert any("migrated" in item for item in changes)
