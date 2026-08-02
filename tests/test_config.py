from pathlib import Path

import pytest

from rubric.config import load_config
from rubric.errors import ConfigurationError


def write_config(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_complete_contract(tmp_path: Path) -> None:
    config = load_config(
        write_config(
            tmp_path / "rubric.toml",
            'schema_version = 1\nbundle = "python-default@1"\ninclude = ["a"]\nexclude = ["b"]\n',
        )
    )
    assert config.schema_version == 1
    assert config.bundle == "python-default@1"
    assert config.include == ("a",)
    assert config.exclude == ("b",)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("schema_version = ", "malformed configuration"),
        ("schema_version = 3\n", "unsupported configuration schema_version"),
        ("schema_version = 1\nsurprise = true\n", "unknown configuration key"),
        ("schema_version = 1\ninclude = [1]\n", "array of rule ID strings"),
        ("schema_version = 1\ninclude = [\"a\", \"a\"]\n", "duplicate rule IDs"),
        (
            "schema_version = 1\ninclude = [\"a\"]\nexclude = [\"a\"]\n",
            "both included and excluded",
        ),
    ],
)
def test_rejects_malformed_contract(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        load_config(write_config(tmp_path / "rubric.toml", text))


def test_missing_config_is_useful(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="configuration file not found"):
        load_config(tmp_path / "missing.toml")


def test_loads_v2_local_registry_and_command_provider(tmp_path: Path) -> None:
    config = load_config(
        write_config(
            tmp_path / "config.toml",
            """schema_version = 2
local_rules = "rules"
[provider]
name = "local-agent"
argv = ["agent", "--json"]
timeout_seconds = 12
""",
        )
    )
    assert config.local_rules == (tmp_path / "rules").resolve()
    assert config.provider is not None
    assert config.provider.argv == ("agent", "--json")
    assert config.provider.timeout_seconds == 12
