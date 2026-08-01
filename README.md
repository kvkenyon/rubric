# Rubric

Rubric turns repository house rules into tested, reviewable static analysis. A provider proposes an ast-grep rule at authoring time; Rubric runs every declared positive and negative example through the real engine and refuses to activate anything that fails. Approved checks are deterministic, local, and provider-free.

The current v0.2 slice supports Python and ast-grep 0.45.x. It includes natural-language authoring, Markdown intake, a Git-backed local rule lifecycle, staged checks, preview-first integrations, six bundled rules, and an offline end-to-end demo.

## Try the real demo

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Git, and an `ast-grep` 0.45.x binary on `PATH`.

```console
./demo/run.sh
```

The demo uses the actual CLI, provider boundary, ast-grep compiler gate, registry, approval path, and checker. Its honestly labeled scripted provider submits a failing first rule, repairs it, passes 6/6 examples, catches a real violation with its `AGENTS.md` citation, verifies the fix, and previews pre-commit/CI setup. See [DEMO.md](DEMO.md).

## Adopt Rubric in a repository

Initialize without overwriting existing files:

```console
rubric init
rubric doctor
```

`rubric init` creates `.rubric/config.toml`, `.rubric/discoveries.json`, `.rubric/candidates/`, and `.rubric/rules/`. Repeated runs preserve every existing file. If a v1 `rubric.toml` exists, its bundle/include/exclude settings are migrated into the new v2 config and the original remains untouched.

Discover likely rules from the conventional files, or name more Markdown files explicitly:

```console
rubric discover
rubric discover AGENTS.md docs/engineering-rules.md
rubric rules list
rubric rules review discovery-agents-12-ab12cd34
rubric rules approve discovery-agents-12-ab12cd34
```

Discovery retains the exact file, line, section, and raw Markdown line. Classification is deliberately a visible heuristic (`likely-static`, `advisory`, `process`, `security`, or `product`) with confidence and rationale; it never activates or generates a rule. Approval records the human decision that permits an intake item to reach authoring.

## Author and approve a rule

Configure a local command provider in `.rubric/config.toml`:

```toml
[provider]
name = "my-agent-bridge"
argv = ["my-agent", "rubric-rule", "--json"]
timeout_seconds = 30
```

Then supply one explicit sentence or one approved discovery plus examples:

```console
rubric author "Never call requests without a timeout" \
  --id require-requests-timeout \
  --examples examples/http-timeouts.yml

rubric author \
  --discovery discovery-agents-12-ab12cd34 \
  --id require-requests-timeout \
  --examples examples/http-timeouts.yml

rubric rules review require-requests-timeout
rubric rules approve require-requests-timeout
rubric check src
```

Examples use readable YAML:

```yaml
positive:
  - name: explicit timeout
    code: requests.get(url, timeout=5)
negative:
  - name: missing timeout
    code: requests.get(url)
severity: error
remediation: Pass timeout= explicitly.
context: Direct requests calls are in scope for this first rule.
```

Rubric makes at most five provider attempts. Structured engine failures become bounded feedback for the next attempt. `.rubric/candidates/<id>/artifact.json` records normalized attempts, provider/model identity when supplied, timestamps, the ast-grep version, validation diagnostics, examples, and original provenance; each attempted YAML rule is stored alongside it. Only a full corpus pass becomes `ready-for-review`, and only explicit approval creates an `active` copy under `.rubric/rules/<id>/`. Rejecting candidates and disabling local rules change inspectable status files rather than deleting evidence.

The provider is an explicit argv/JSON protocol: no shell, bounded input and output, a hard timeout, no stored stderr, and no implicit repository upload. Rubric sends only the sentence, declared examples, optional bounded context, and prior structured feedback. See [the provider contract](docs/provider-contract.md) to connect a local agent or an optional hosted-provider bridge.

## Check changed files and add integrations

```console
rubric check src tests
rubric check --format json src
rubric check --staged

# Preview only (the default)
rubric integrate all
rubric integrate pre-commit
rubric integrate github-actions

# Explicitly write the previewed files
rubric integrate all --apply
```

Integration apply is idempotent and refuses to overwrite a differing GitHub Actions file or a modified managed pre-commit block. The generated local pre-commit hook calls `rubric check --staged`; the generated action installs Rubric from this public repository plus a pinned ast-grep 0.45.0 CLI before running `rubric check .`. Teams should replace the generated `@main` source reference with a release tag or commit pin when one is available.

Checks exit `0` when clean, `1` for violations, and `2` for configuration, engine, provider, or runtime errors. Existing v1 built-in finding JSON remains stable; local findings add a `source` object and human output cites the source rule. Findings are sorted by file, location, rule ID, and message.

## Architecture and safety boundaries

- `engine/protocol.py` is the engine-neutral boundary; only `engine/ast_grep.py` knows ast-grep commands, versions, test fixtures, and scan JSON.
- `provider.py` owns the bounded argv/JSON process boundary. Provider behavior is absent from normal checks.
- `authoring.py` owns the maximum-five compile/test/repair loop and evidence artifact.
- `intake.py`, `rules.py`, and `workspace.py` own deterministic provenance and review state in ordinary files.
- `registry.py` loads bundled and approved local rules as the same typed registry inputs.
- `integration.py` and `staged.py` own preview/apply plans and deterministic Git selection.
- `bundles/` and `tests/golden/astgrep/` remain versioned product/golden data.

Known boundaries are explicit: Python/ast-grep only; the intake classifier is intentionally conservative and heuristic; ast-grep does not resolve aliases or types; and `--staged` selects names from the Git index but analyzes current working-tree contents. A future semantic-engine adapter can cover alias/dataflow cases without changing the provider, compiler, registry, or approval contracts.

## Development

```console
uv run --python 3.11 pytest
uv build
ast-grep test --config tests/golden/astgrep/sgconfig.yml
```

Tests use scripted providers and injected clocks for deterministic coverage. No hosted credential or network access is required.

Licensed under Apache-2.0. See [LICENSE](LICENSE).
