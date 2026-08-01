# rubric

Rubric compiles natural-language house rules - the kind of statements found in
`CLAUDE.md` / `AGENTS.md` files, agent skills, and team style guides - into
tested, versioned static-analysis rules that run deterministically in
pre-commit, CI, and agent-coding harnesses.

The analyzer engines already exist (Semgrep, ast-grep, flake8/pylint plugins,
Ruff banned-API config, import-linter). Rubric is the missing front half: an
LLM-assisted compiler that turns "never swallow exceptions without logging"
into a candidate rule plus positive and negative test cases, a review surface,
and a rule registry those engines enforce.

Status: early design. See the design report once the landscape scout lands.
