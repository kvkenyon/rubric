"""Deterministic Markdown intake with line-level provenance."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Sequence

from markdown_it import MarkdownIt

from rubric.errors import WorkspaceError
from rubric.workspace import WORKSPACE_SCHEMA_VERSION, Workspace, read_json, write_json

_DIRECTIVE = re.compile(
    r"\b(?:never|always|must|must not|do not|don't|avoid|require|required|prefer|use|keep|ensure)\b",
    re.IGNORECASE,
)

_PROCESS = {
    "commit",
    "pull request",
    "before merging",
    "release",
    "run tests",
    "push",
    "branch",
    "reviewer",
    "workflow",
}
_SECURITY = {"secret", "credential", "password", "token", "vulnerability", "threat model"}
_PRODUCT = {"customer", "user experience", "roadmap", "product", "pricing", "brand"}
_STATIC = {
    "call",
    "function",
    "method",
    "class",
    "import",
    "timeout",
    "exception",
    "logging",
    "print(",
    "datetime",
    "syntax",
    "annotation",
    "decorator",
    "argument",
    "keyword",
    "python",
    "pathlib",
    "os.path",
}


def _classification(statement: str) -> tuple[str, float, str]:
    lowered = statement.lower()
    if any(term in lowered for term in _SECURITY):
        return (
            "security",
            0.82,
            "Security-sensitive prose needs human scoping before static-rule generation.",
        )
    if any(term in lowered for term in _PROCESS):
        return ("process", 0.9, "This appears to govern repository actions rather than source syntax.")
    if any(term in lowered for term in _PRODUCT):
        return ("product", 0.78, "This appears to describe product judgment rather than a code pattern.")
    if any(term in lowered for term in _STATIC) or re.search(r"`[^`]+`", statement):
        return (
            "likely-static",
            0.86,
            "The statement names a source-level construct or call pattern; engine tests are still required.",
        )
    return (
        "advisory",
        0.62,
        "No clear source-level predicate was found; a reviewer may override this heuristic.",
    )


def _source_name(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _identifier(source_file: str, line: int, statement: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", Path(source_file).stem.lower()).strip("-") or "rule"
    digest = hashlib.sha256(f"{source_file}:{line}:{statement}".encode()).hexdigest()[:8]
    return f"discovery-{stem}-{line}-{digest}"


def extract_markdown(path: Path, root: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as exc:
        raise WorkspaceError(f"Markdown source not found: {path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkspaceError(f"cannot read Markdown source {path}: {exc}") from exc
    source_file = _source_name(path, root)
    headings: list[tuple[int, str]] = []
    pending_heading: int | None = None
    items: list[dict[str, Any]] = []
    tokens = MarkdownIt("commonmark").parse("\n".join(lines))
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            pending_heading = int(token.tag[1:])
            continue
        if token.type != "inline":
            continue
        if pending_heading is not None:
            headings = [entry for entry in headings if entry[0] < pending_heading]
            headings.append((pending_heading, token.content.strip()))
            pending_heading = None
            continue
        previous_type = tokens[index - 1].type if index else ""
        if previous_type != "paragraph_open" or token.map is None:
            continue
        statement = token.content.strip()
        if not _DIRECTIVE.search(statement):
            continue
        classification, confidence, reason = _classification(statement)
        section = " > ".join(title for _, title in headings)
        start, end = token.map
        line_number = start + 1
        raw_line = "\n".join(lines[start:end])
        item_id = _identifier(source_file, line_number, statement)
        items.append(
            {
                "id": item_id,
                "statement": statement,
                "classification": classification,
                "confidence": confidence,
                "reason": reason,
                "review_status": "pending",
                "source": {
                    "file": source_file,
                    "line": line_number,
                    "end_line": end,
                    "section": section,
                    "raw": raw_line,
                },
            }
        )
    return items


def discover(workspace: Workspace, paths: Sequence[Path]) -> tuple[dict[str, Any], ...]:
    sources = list(paths)
    if not sources:
        sources = [workspace.root / name for name in ("AGENTS.md", "CLAUDE.md") if (workspace.root / name).is_file()]
    resolved: list[Path] = []
    for path in sources:
        candidate = path if path.is_absolute() else workspace.root / path
        if candidate.suffix.lower() != ".md":
            raise WorkspaceError(f"discovery source must be Markdown: {path}")
        resolved.append(candidate.resolve())
    resolved.sort(key=lambda value: _source_name(value, workspace.root))

    document = read_json(workspace.discoveries_path, label="discovery index")
    if (
        not isinstance(document, dict)
        or isinstance(document.get("schema_version"), bool)
        or document.get("schema_version") != WORKSPACE_SCHEMA_VERSION
    ):
        raise WorkspaceError("unsupported discovery index schema")
    old_items = document.get("items")
    if not isinstance(old_items, list):
        raise WorkspaceError("invalid discovery index: 'items' must be an array")
    old_by_id = {
        item["id"]: item
        for item in old_items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    scanned_names = {_source_name(path, workspace.root) for path in resolved}
    retained = [
        item
        for item in old_items
        if isinstance(item, dict)
        and isinstance(item.get("source"), dict)
        and item["source"].get("file") not in scanned_names
    ]
    discovered: list[dict[str, Any]] = []
    for path in resolved:
        for item in extract_markdown(path, workspace.root):
            previous = old_by_id.get(item["id"])
            if previous is not None and previous.get("review_status") in {"accepted", "rejected"}:
                item["review_status"] = previous["review_status"]
            discovered.append(item)
    combined = retained + discovered
    combined.sort(key=lambda item: (item["source"]["file"], item["source"]["line"], item["id"]))
    write_json(
        workspace.discoveries_path,
        {"schema_version": WORKSPACE_SCHEMA_VERSION, "items": combined},
    )
    return tuple(discovered)


def load_discoveries(workspace: Workspace) -> list[dict[str, Any]]:
    document = read_json(workspace.discoveries_path, label="discovery index")
    if (
        not isinstance(document, dict)
        or isinstance(document.get("schema_version"), bool)
        or document.get("schema_version") != WORKSPACE_SCHEMA_VERSION
    ):
        raise WorkspaceError("unsupported discovery index schema")
    items = document.get("items")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise WorkspaceError("invalid discovery index")
    return items


def find_discovery(workspace: Workspace, item_id: str) -> dict[str, Any]:
    matches = [item for item in load_discoveries(workspace) if item.get("id") == item_id]
    if not matches:
        raise WorkspaceError(f"unknown discovery: {item_id}")
    return matches[0]


def set_discovery_status(workspace: Workspace, item_id: str, status: str) -> dict[str, Any]:
    items = load_discoveries(workspace)
    match: dict[str, Any] | None = None
    for item in items:
        if item.get("id") == item_id:
            item["review_status"] = status
            match = item
            break
    if match is None:
        raise WorkspaceError(f"unknown discovery: {item_id}")
    write_json(
        workspace.discoveries_path,
        {"schema_version": WORKSPACE_SCHEMA_VERSION, "items": items},
    )
    return match
