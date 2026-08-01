"""Deterministic selection of files from Git's staged index."""

from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath
from typing import Callable

from rubric.errors import ConfigurationError

GitRunner = Callable[..., subprocess.CompletedProcess[bytes]]


def select_staged_files(
    root: Path,
    *,
    runner: GitRunner = subprocess.run,
) -> tuple[Path, ...]:
    try:
        process = runner(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", "--"],
            cwd=root,
            check=False,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise ConfigurationError("git executable not found; --staged requires Git") from exc
    except OSError as exc:
        raise ConfigurationError(f"failed to inspect staged files: {exc}") from exc
    if process.returncode != 0:
        raise ConfigurationError(f"git staged-file query failed with status {process.returncode}")
    try:
        names = [name.decode("utf-8") for name in process.stdout.split(b"\0") if name]
    except UnicodeDecodeError as exc:
        raise ConfigurationError("staged paths are not valid UTF-8") from exc
    selected: list[Path] = []
    resolved_root = root.resolve()
    for name in names:
        posix = PurePosixPath(name)
        if posix.is_absolute() or ".." in posix.parts:
            raise ConfigurationError(f"unsafe staged path reported by Git: {name}")
        candidate = (root / Path(*posix.parts)).resolve()
        try:
            candidate.relative_to(resolved_root)
        except ValueError as exc:
            raise ConfigurationError(f"unsafe staged path reported by Git: {name}") from exc
        if candidate.is_file():
            selected.append(Path(*posix.parts))
    return tuple(sorted(set(selected), key=lambda path: path.as_posix()))
