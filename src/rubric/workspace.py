"""Versioned, inspectable local workspace files."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from rubric.config import DEFAULT_BUNDLE, load_config
from rubric.errors import WorkspaceError

WORKSPACE_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def directory(self) -> Path:
        return self.root / ".rubric"

    @property
    def config_path(self) -> Path:
        return self.directory / "config.toml"

    @property
    def discoveries_path(self) -> Path:
        return self.directory / "discoveries.json"

    @property
    def candidates_dir(self) -> Path:
        return self.directory / "candidates"

    @property
    def rules_dir(self) -> Path:
        return self.directory / "rules"


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def write_json(path: Path, document: Any) -> None:
    atomic_write_text(path, json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: Path, *, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise WorkspaceError(f"{label} not found: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceError(f"cannot load {label} {path}: {exc}") from exc


def require_workspace(root: Path | None = None) -> Workspace:
    workspace = Workspace((root or Path.cwd()).resolve())
    if not workspace.config_path.is_file():
        raise WorkspaceError(f"Rubric workspace not initialized at {workspace.root}; run 'rubric init'")
    return workspace


def resolve_config_path(explicit: Path | None, root: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    root = root or Path.cwd()
    local = root / ".rubric" / "config.toml"
    return local if local.is_file() else root / "rubric.toml"


def initialize_workspace(
    root: Path,
    *,
    provider_argv: Sequence[str] = (),
    provider_timeout: float = 30,
) -> tuple[Workspace, tuple[str, ...]]:
    if isinstance(provider_timeout, bool) or not 0.1 <= provider_timeout <= 120:
        raise WorkspaceError("provider timeout must be between 0.1 and 120 seconds")
    root = root.resolve()
    if not root.is_dir():
        raise WorkspaceError(f"repository directory not found: {root}")
    workspace = Workspace(root)
    for directory in (workspace.directory, workspace.candidates_dir, workspace.rules_dir):
        if directory.exists() and not directory.is_dir():
            raise WorkspaceError(f"cannot initialize workspace; path exists and is not a directory: {directory}")
        directory.mkdir(exist_ok=True)
    changes: list[str] = []

    if workspace.config_path.exists():
        changes.append(f"kept existing {workspace.config_path.relative_to(root)}")
    else:
        legacy_path = root / "rubric.toml"
        bundle = DEFAULT_BUNDLE
        include: tuple[str, ...] = ()
        exclude: tuple[str, ...] = ()
        if legacy_path.is_file():
            legacy = load_config(legacy_path)
            bundle, include, exclude = legacy.bundle, legacy.include, legacy.exclude
        lines = [
            "schema_version = 2",
            f"bundle = {json.dumps(bundle)}",
            f"include = {json.dumps(list(include))}",
            f"exclude = {json.dumps(list(exclude))}",
            'local_rules = "rules"',
        ]
        if provider_argv:
            if any(not argument for argument in provider_argv):
                raise WorkspaceError("provider argv entries must be non-empty")
            lines.extend(
                [
                    "",
                    "[provider]",
                    f"name = {json.dumps(Path(provider_argv[0]).name or 'command')}",
                    f"argv = {json.dumps(list(provider_argv))}",
                    f"timeout_seconds = {provider_timeout:g}",
                ]
            )
        atomic_write_text(workspace.config_path, "\n".join(lines) + "\n")
        suffix = " (migrated from rubric.toml)" if legacy_path.is_file() else ""
        changes.append(f"created {workspace.config_path.relative_to(root)}{suffix}")

    if workspace.discoveries_path.exists():
        changes.append(f"kept existing {workspace.discoveries_path.relative_to(root)}")
    else:
        write_json(
            workspace.discoveries_path,
            {"schema_version": WORKSPACE_SCHEMA_VERSION, "items": []},
        )
        changes.append(f"created {workspace.discoveries_path.relative_to(root)}")
    return workspace, tuple(changes)


Clock = Callable[[], str]
