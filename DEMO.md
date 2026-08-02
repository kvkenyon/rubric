# Rubric demo

Run the complete offline demo from the repository root:

```console
./demo/run.sh
```

It creates a temporary Python repository, initializes `.rubric/`, discovers an `AGENTS.md` sentence with file/line/section provenance, and uses the production command/JSON provider boundary. The bundled provider is deliberately scripted: attempt one only covers `requests.get`, so the real ast-grep test gate rejects it; attempt two adds `requests.post` and passes all six examples. The same production paths then review and approve the rule, find a real source violation, verify a real fix, and preview pre-commit and GitHub Actions files without writing them.

The demo is network-free and does not import or call `requests`; ast-grep analyzes the source text. It requires Python 3.11+, `uv`, Git, and ast-grep 0.45.x. Generated demo repositories are left in the system temporary directory so you can inspect `.rubric/candidates/` and `.rubric/rules/`; remove them when finished.

To use a real local agent or hosted-provider bridge, edit the generated `.rubric/config.toml` `[provider]` table so `argv` names its executable and arguments. The executable must read one request JSON object from stdin and write one response JSON object to stdout. See [the provider contract](docs/provider-contract.md). Rubric never invokes a shell, passes repository source beyond the declared examples, or exposes the process environment in its artifacts.
