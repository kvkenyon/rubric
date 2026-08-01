# Rubric

Rubric is a deterministic, offline enforcement CLI for repository house rules. This first product slice ships a versioned Python rule bundle and runs it with ast-grep 0.45.x. It does not install tools, call a model, or access the network.

## Quickstart

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), and an `ast-grep` 0.45.x binary on `PATH`.

```console
$ uv sync
$ uv run rubric doctor
usable: ast-grep 0.45.0 is usable (supported: 0.45.x)
$ uv run rubric check src tests
$ uv run rubric check --format json src tests
```

`rubric check` exits `0` when clean, `1` when it finds violations, and `2` for configuration, engine, or runtime errors. Text is intended for people; schema-versioned JSON is stable input for agents and CI.

## `rubric.toml`

Rubric reads `rubric.toml` from the current directory unless `--config` names another file. The complete v1 contract is:

```toml
schema_version = 1
bundle = "python-default@1"

# Empty include selects every rule in the bundle.
include = ["no-print-in-library"]
exclude = []
```

Unknown keys, schema versions, bundles, and rule IDs are errors. `include` and `exclude` contain unique rule ID strings and may not overlap. The built-in bundle contains six rules recovered from the original ast-grep feasibility prototype; their adversarial examples and accepted engine snapshots live under `tests/golden/astgrep/`.

The `RUBRIC_AST_GREP` environment variable may name a specific executable, primarily for controlled CI and diagnostics. Rubric never downloads or installs it.

## Output contract

Each normalized finding includes `rule_id`, `severity`, `file`, 1-based `line` and `column`, `message`, the original `house_rule`, `remediation`, and a nullable `engine_limitation`. JSON documents declare `schema_version = "1.0"`, tool identity, status, findings, and errors. Findings are ordered by file, location, rule ID, and message.

## Architecture boundaries

- `config.py`, `registry.py`, `models.py`, and `application.py` own engine-neutral contracts.
- `engine/protocol.py` is the typed analysis boundary.
- `engine/ast_grep.py` alone knows ast-grep versions, commands, exit behavior, and raw JSON.
- `bundles/python-default-v1/` is immutable, local product data packaged in wheels and sdists.
- `output.py` owns stable human and machine rendering.

This slice intentionally excludes natural-language compilation, LLM/provider calls, Semgrep, autofix, pre-commit installation, agent hooks, SARIF, hosted registries, and UI.

## Development

```console
uv run pytest
uv build
ast-grep test --config tests/golden/astgrep/sgconfig.yml
```

Tests mock subprocesses for deterministic unit coverage and run focused e2e checks when an installed ast-grep 0.45.x is available.

Licensed under Apache-2.0. See `LICENSE`.
