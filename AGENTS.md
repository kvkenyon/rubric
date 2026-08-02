# Project agent memory

This file is the project's committed home for project-intrinsic agent knowledge: build, test, release, architecture, and sharp-edge notes that should travel with the code.

- Use `uv run --python 3.11 pytest` for the full suite and `uv build` for both package artifacts.
- Keep engine-specific behavior behind `src/rubric/engine/protocol.py`; the current adapter and support window live in `src/rubric/engine/ast_grep.py`.
- Treat `src/rubric/bundles/` and `tests/golden/astgrep/` as versioned product/golden data. Run `ast-grep test --config tests/golden/astgrep/sgconfig.yml` after changing bundled rules.
- Keep provider execution behind `src/rubric/provider.py`'s bounded argv/JSON contract; normal checks must remain provider-free and offline.
- Run `./demo/run.sh` to validate the prose-to-approved-rule product path with the deterministic scripted provider.

## Maintaining this file

Keep this file for knowledge useful to almost every future agent session in this project.
Do not repeat what the codebase already shows; point to the authoritative file or command instead.
Prefer rewriting or pruning existing entries over appending new ones.
When updating this file, preserve this bar for all agents and keep entries concise.
