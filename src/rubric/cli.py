"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence, TextIO

from rubric.application import run_check
from rubric.config import load_config
from rubric.engine.ast_grep import AstGrepEngine
from rubric.engine.protocol import EngineStatusKind
from rubric.errors import RubricError
from rubric.output import render_error_text, render_json, render_text
from rubric.registry import load_bundle

EXIT_CLEAN = 0
EXIT_VIOLATIONS = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rubric", description="Deterministic offline house-rule enforcement")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("doctor", help="check whether the local analysis engine is usable")
    check = subparsers.add_parser("check", help="check paths with the local bundled rules")
    check.add_argument("paths", nargs="+", type=Path, help="file or directory paths to check")
    check.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    check.add_argument(
        "--config",
        type=Path,
        default=Path("rubric.toml"),
        help="configuration path (default: rubric.toml)",
    )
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
        config = load_config(arguments.config)
        bundle = load_bundle(config.bundle)
        findings = run_check(arguments.paths, config, bundle, _engine())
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
    return _check(arguments, output, errors)


if __name__ == "__main__":
    raise SystemExit(main())
