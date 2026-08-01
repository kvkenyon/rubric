"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence, TextIO

from rubric.application import run_check
from rubric.authoring import author_rule
from rubric.config import load_config
from rubric.engine.ast_grep import AstGrepEngine
from rubric.engine.protocol import EngineStatusKind
from rubric.errors import ConfigurationError, RubricError
from rubric.integration import apply_integrations, plan_integrations, render_integration_plan
from rubric.intake import discover
from rubric.output import render_error_text, render_json, render_text
from rubric.provider import CommandProvider
from rubric.registry import load_bundle
from rubric.rules import approve_rule, disable_rule, list_rules, reject_rule, review_rule
from rubric.staged import select_staged_files
from rubric.workspace import Workspace, initialize_workspace, require_workspace, resolve_config_path

EXIT_CLEAN = 0
EXIT_VIOLATIONS = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rubric",
        description="Turn repository house rules into tested, reviewable static analysis",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("doctor", help="check whether the local analysis engine is usable")

    init = subparsers.add_parser("init", help="initialize a local .rubric workspace without overwriting files")
    init.add_argument("root", nargs="?", type=Path, default=Path("."), help="repository root")
    init.add_argument("--provider-command", help="provider executable (invoked directly, never through a shell)")
    init.add_argument(
        "--provider-arg",
        action="append",
        default=[],
        help="provider argv item; repeat for each argument",
    )
    init.add_argument("--provider-timeout", type=float, default=30, help="provider timeout in seconds")

    intake = subparsers.add_parser("discover", help="find reviewable house-rule statements in Markdown")
    intake.add_argument("paths", nargs="*", type=Path, help="Markdown files (default: AGENTS.md and CLAUDE.md)")

    author = subparsers.add_parser("author", help="compile one reviewed sentence into a tested candidate")
    author.add_argument("statement", nargs="?", help="explicit house-rule sentence")
    author.add_argument("--discovery", help="approved discovery ID to author")
    author.add_argument("--examples", required=True, type=Path, help="positive/negative examples YAML")
    author.add_argument("--language", choices=("python",), default="python")
    author.add_argument("--id", dest="rule_id", help="stable lowercase kebab-case rule ID")
    author.add_argument("--max-attempts", type=int, default=5, help="bounded provider attempts (1-5)")

    rules = subparsers.add_parser("rules", help="review and manage discoveries, candidates, and local rules")
    rule_commands = rules.add_subparsers(dest="rules_command", required=True)
    rule_commands.add_parser("list", help="list all local lifecycle records")
    review = rule_commands.add_parser("review", help="show a review summary or the full JSON record")
    review.add_argument("id")
    review.add_argument("--format", choices=("text", "json"), default="text")
    approve = rule_commands.add_parser("approve", help="accept a discovery or activate a passing candidate")
    approve.add_argument("id")
    reject = rule_commands.add_parser("reject", help="reject a discovery or unapproved candidate")
    reject.add_argument("id")
    disable = rule_commands.add_parser("disable", help="disable an active local rule without deleting it")
    disable.add_argument("id")

    check = subparsers.add_parser("check", help="check paths with bundled and approved local rules")
    check.add_argument("paths", nargs="*", type=Path, help="file or directory paths to check")
    check.add_argument("--staged", action="store_true", help="check staged added/copied/modified/renamed files")
    check.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    check.add_argument(
        "--config",
        type=Path,
        default=None,
        help="configuration path (default: .rubric/config.toml, then rubric.toml)",
    )

    integrate = subparsers.add_parser("integrate", help="preview or apply pre-commit and CI integration")
    integrate.add_argument(
        "target",
        nargs="?",
        choices=("pre-commit", "github-actions", "all"),
        default="all",
    )
    integrate.add_argument("--apply", action="store_true", help="write the previewed integration files")
    return parser


def _engine() -> AstGrepEngine:
    return AstGrepEngine(os.environ.get("RUBRIC_AST_GREP", "ast-grep"))


def _doctor(stdout: TextIO) -> int:
    status = _engine().doctor()
    stdout.write(f"{status.kind.value}: {status.message}\n")
    return EXIT_CLEAN if status.kind is EngineStatusKind.USABLE else EXIT_ERROR


def _check(arguments: argparse.Namespace, stdout: TextIO, stderr: TextIO) -> int:
    output_format: str = arguments.format
    try:
        if arguments.staged and arguments.paths:
            raise ConfigurationError("--staged cannot be combined with explicit paths")
        config_path = resolve_config_path(arguments.config)
        config = load_config(config_path)
        bundle = load_bundle(config.bundle, local_rules_dir=config.local_rules)
        paths = list(select_staged_files(Path.cwd())) if arguments.staged else arguments.paths
        if not paths:
            if arguments.staged:
                findings = []
            else:
                raise ConfigurationError("at least one path is required (or use --staged)")
        else:
            findings = run_check(paths, config, bundle, _engine())
    except RubricError as exc:
        if output_format == "json":
            stdout.write(render_json("error", errors=(str(exc),)))
        else:
            stderr.write(render_error_text(str(exc)))
        return EXIT_ERROR
    if output_format == "json":
        stdout.write(render_json("violations" if findings else "clean", findings))
    else:
        stdout.write(render_text(findings))
    return EXIT_VIOLATIONS if findings else EXIT_CLEAN


def _init(arguments: argparse.Namespace, stdout: TextIO) -> int:
    if arguments.provider_arg and not arguments.provider_command:
        raise ConfigurationError("--provider-arg requires --provider-command")
    argv = (
        (arguments.provider_command, *arguments.provider_arg)
        if arguments.provider_command
        else ()
    )
    _, changes = initialize_workspace(
        arguments.root,
        provider_argv=argv,
        provider_timeout=arguments.provider_timeout,
    )
    stdout.write("Rubric workspace ready.\n")
    for change in changes:
        stdout.write(f"  {change}\n")
    return EXIT_CLEAN


def _discover(arguments: argparse.Namespace, stdout: TextIO) -> int:
    workspace = require_workspace()
    items = discover(workspace, arguments.paths)
    if not items:
        stdout.write("No directive-like statements found. The classifier is heuristic; name more Markdown files if needed.\n")
        return EXIT_CLEAN
    for item in items:
        source = item["source"]
        stdout.write(
            f"{item['id']}  {item['classification']} ({item['confidence']:.2f})  "
            f"{source['file']}:{source['line']}  {item['statement']}\n"
        )
    stdout.write(
        "Classifier labels are suggestions, not verdicts. Review each item before authoring or rejection.\n"
    )
    return EXIT_CLEAN


def _author(arguments: argparse.Namespace, stdout: TextIO) -> int:
    workspace = require_workspace()
    config = load_config(workspace.config_path)
    if config.provider is None:
        raise ConfigurationError(
            "no command provider configured; add [provider] argv/name/timeout_seconds to .rubric/config.toml"
        )
    if arguments.statement is not None and arguments.discovery is not None:
        raise ConfigurationError("provide a statement or --discovery, not both")
    outcome = author_rule(
        workspace,
        CommandProvider(config.provider, cwd=workspace.root),
        _engine(),
        statement=arguments.statement,
        discovery_id=arguments.discovery,
        examples_path=arguments.examples,
        rule_id=arguments.rule_id,
        max_attempts=arguments.max_attempts,
        progress=lambda message: stdout.write(message + "\n"),
    )
    stdout.write(f"Ready for review: {outcome.path.relative_to(workspace.root).as_posix()}/\n")
    stdout.write(f"Next: rubric rules review {outcome.rule_id}\n")
    stdout.write(f"Then: rubric rules approve {outcome.rule_id}\n")
    return EXIT_CLEAN


def _rules(arguments: argparse.Namespace, stdout: TextIO) -> int:
    workspace = require_workspace()
    if arguments.rules_command == "list":
        records = list_rules(workspace)
        if not records:
            stdout.write("No discoveries, candidates, or local rules.\n")
        else:
            for record in records:
                stdout.write(
                    f"{record['id']}\t{record['kind']}\t{record['status']}\t{record['summary']}\n"
                )
        return EXIT_CLEAN
    if arguments.rules_command == "review":
        kind, document = review_rule(workspace, arguments.id)
        if arguments.format == "json":
            stdout.write(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        else:
            stdout.write(_render_review(workspace, kind, arguments.id, document))
        return EXIT_CLEAN
    if arguments.rules_command == "approve":
        status = approve_rule(workspace, arguments.id)
        stdout.write(f"{arguments.id}: {status}\n")
        return EXIT_CLEAN
    if arguments.rules_command == "reject":
        status = reject_rule(workspace, arguments.id)
        stdout.write(f"{arguments.id}: {status}\n")
        return EXIT_CLEAN
    status = disable_rule(workspace, arguments.id)
    stdout.write(f"{arguments.id}: {status}\n")
    return EXIT_CLEAN


def _render_review(
    workspace: Workspace,
    kind: str,
    identifier: str,
    document: dict[str, Any],
) -> str:
    lines = [f"Reviewing {kind} {identifier}"]
    if kind == "discovery":
        source = document.get("source", {})
        lines.extend(
            [
                f"Status: {document.get('review_status')}",
                f"Classification: {document.get('classification')} (confidence {document.get('confidence')})",
                f"Statement: {document.get('statement')}",
                f"Source: {source.get('file')}:{source.get('line')} ({source.get('section')})",
                f"Reason: {document.get('reason')}",
            ]
        )
        return "\n".join(lines) + "\n"

    statement = document.get("statement", {})
    source = statement.get("source", {}) if isinstance(statement, dict) else {}
    provider = document.get("provider", {})
    engine = document.get("engine", {})
    examples = document.get("examples", {})
    positive = examples.get("positive", []) if isinstance(examples, dict) else []
    negative = examples.get("negative", []) if isinstance(examples, dict) else []
    lines.extend(
        [
            f"Status: {document.get('status')}",
            f"Statement: {statement.get('text') if isinstance(statement, dict) else ''}",
            f"Source: {source.get('file')}:{source.get('line')} ({source.get('section')})",
            f"Provider: {provider.get('name')} / {provider.get('model') or 'model not reported'}",
            f"Engine: {engine.get('name')} {engine.get('version')}",
            f"Examples: {len(positive)} positive, {len(negative)} negative",
            "Attempts:",
        ]
    )
    attempts = document.get("attempts", [])
    if isinstance(attempts, list):
        for attempt in attempts:
            if not isinstance(attempt, dict):
                continue
            validation = attempt.get("validation")
            if isinstance(validation, dict):
                status = "passed" if validation.get("passed") else "failed"
                score = f"{validation.get('passed_examples')}/{validation.get('total_examples')}"
                lines.append(f"  {attempt.get('number')}: {status} ({score} examples)")
            elif "provider_error" in attempt:
                lines.append(f"  {attempt.get('number')}: provider error ({attempt['provider_error']})")
            elif "engine_error" in attempt:
                lines.append(f"  {attempt.get('number')}: engine error ({attempt['engine_error']})")
    rule_path = (
        workspace.candidates_dir / identifier / "rule.yml"
        if kind == "candidate"
        else workspace.rules_dir / identifier / "engine" / "rule.yml"
    )
    if rule_path.is_file():
        lines.append(f"Rule: {rule_path.relative_to(workspace.root).as_posix()}")
        lines.append(rule_path.read_text(encoding="utf-8").rstrip())
    return "\n".join(lines) + "\n"


def _integrate(arguments: argparse.Namespace, stdout: TextIO) -> int:
    workspace = require_workspace()
    changes = plan_integrations(workspace.root, arguments.target)
    if arguments.apply:
        apply_integrations(changes)
    stdout.write(render_integration_plan(changes, workspace.root, apply=arguments.apply))
    return EXIT_CLEAN


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    output = stdout or sys.stdout
    errors = stderr or sys.stderr
    arguments = build_parser().parse_args(argv)
    if arguments.command == "doctor":
        return _doctor(output)
    if arguments.command == "check":
        return _check(arguments, output, errors)
    try:
        if arguments.command == "init":
            return _init(arguments, output)
        if arguments.command == "discover":
            return _discover(arguments, output)
        if arguments.command == "author":
            return _author(arguments, output)
        if arguments.command == "rules":
            return _rules(arguments, output)
        return _integrate(arguments, output)
    except RubricError as exc:
        errors.write(render_error_text(str(exc)))
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
