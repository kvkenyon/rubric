"""Human review and local rule lifecycle operations."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from rubric.errors import WorkspaceError
from rubric.intake import load_discoveries, set_discovery_status
from rubric.workspace import Clock, Workspace, read_json, utc_now, write_json


def _artifact_directories(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name)


def _artifact(path: Path) -> dict[str, Any]:
    document = read_json(path / "artifact.json", label="rule artifact")
    if (
        not isinstance(document, dict)
        or isinstance(document.get("schema_version"), bool)
        or document.get("schema_version") != 1
    ):
        raise WorkspaceError(f"invalid rule artifact: {path / 'artifact.json'}")
    if (
        not isinstance(document.get("id"), str)
        or not isinstance(document.get("status"), str)
        or not isinstance(document.get("statement"), dict)
        or not isinstance(document.get("provider"), dict)
        or not isinstance(document.get("engine"), dict)
        or not isinstance(document.get("examples"), dict)
        or not isinstance(document.get("attempts"), list)
    ):
        raise WorkspaceError(f"invalid rule artifact fields: {path / 'artifact.json'}")
    return document


def _discovery_or_none(workspace: Workspace, identifier: str) -> dict[str, Any] | None:
    return next(
        (item for item in load_discoveries(workspace) if item.get("id") == identifier),
        None,
    )


def list_rules(workspace: Workspace) -> tuple[dict[str, str], ...]:
    records: list[dict[str, str]] = []
    for item in load_discoveries(workspace):
        identifier = item.get("id")
        if isinstance(identifier, str):
            records.append(
                {
                    "id": identifier,
                    "kind": "discovery",
                    "status": str(item.get("review_status", "invalid")),
                    "summary": str(item.get("statement", "")),
                }
            )
    for kind, root in (("candidate", workspace.candidates_dir), ("local-rule", workspace.rules_dir)):
        for path in _artifact_directories(root):
            artifact = _artifact(path)
            records.append(
                {
                    "id": str(artifact.get("id", path.name)),
                    "kind": kind,
                    "status": str(artifact.get("status", "invalid")),
                    "summary": str(artifact.get("statement", {}).get("text", "")),
                }
            )
    records.sort(key=lambda record: (record["id"], record["kind"], record["status"]))
    return tuple(records)


def review_rule(workspace: Workspace, identifier: str) -> tuple[str, dict[str, Any]]:
    discovery = _discovery_or_none(workspace, identifier)
    if discovery is not None:
        return "discovery", discovery
    candidate = workspace.candidates_dir / identifier
    if candidate.is_dir():
        return "candidate", _artifact(candidate)
    local = workspace.rules_dir / identifier
    if local.is_dir():
        return "local-rule", _artifact(local)
    raise WorkspaceError(f"unknown discovery, candidate, or local rule: {identifier}")


def approve_rule(
    workspace: Workspace,
    identifier: str,
    *,
    clock: Clock = utc_now,
) -> str:
    discovery = _discovery_or_none(workspace, identifier)
    if discovery is not None:
        if discovery.get("review_status") == "rejected":
            raise WorkspaceError(f"discovery {identifier} was rejected; rediscover changed prose to reconsider it")
        set_discovery_status(workspace, identifier, "accepted")
        return "accepted-for-authoring"

    candidate_dir = workspace.candidates_dir / identifier
    if candidate_dir.is_dir():
        candidate = _artifact(candidate_dir)
        if candidate.get("status") not in {"ready-for-review", "approved"}:
            raise WorkspaceError(
                f"candidate {identifier} is {candidate.get('status')!r}; only a passing candidate can be approved"
            )
        destination = workspace.rules_dir / identifier
        if destination.exists():
            raise WorkspaceError(f"local rule already exists; refusing to overwrite: {destination}")
        missing = [
            path.name
            for path in (candidate_dir / "rule.yml", candidate_dir / "examples.json")
            if not path.is_file()
        ]
        if missing:
            raise WorkspaceError(
                f"candidate {identifier} is incomplete; missing review artifact(s): {', '.join(missing)}"
            )
        shutil.copytree(candidate_dir, destination)
        engine_directory = destination / "engine"
        engine_directory.mkdir()
        shutil.copy2(destination / "rule.yml", engine_directory / "rule.yml")
        approved_at = clock()
        active = _artifact(destination)
        active["status"] = "active"
        active["approved_at"] = approved_at
        active["updated_at"] = approved_at
        write_json(destination / "artifact.json", active)
        candidate["status"] = "approved"
        candidate["approved_at"] = approved_at
        candidate["updated_at"] = approved_at
        candidate["registry_path"] = destination.relative_to(workspace.root).as_posix()
        write_json(candidate_dir / "artifact.json", candidate)
        return "active"

    local_dir = workspace.rules_dir / identifier
    if local_dir.is_dir():
        artifact = _artifact(local_dir)
        if artifact.get("status") != "disabled":
            raise WorkspaceError(f"local rule {identifier} is already {artifact.get('status')!r}")
        changed_at = clock()
        artifact["status"] = "active"
        artifact["updated_at"] = changed_at
        artifact["enabled_at"] = changed_at
        write_json(local_dir / "artifact.json", artifact)
        return "active"
    raise WorkspaceError(f"unknown discovery or candidate: {identifier}")


def reject_rule(workspace: Workspace, identifier: str, *, clock: Clock = utc_now) -> str:
    discovery = _discovery_or_none(workspace, identifier)
    if discovery is not None:
        set_discovery_status(workspace, identifier, "rejected")
        return "rejected"
    candidate_dir = workspace.candidates_dir / identifier
    if not candidate_dir.is_dir():
        if (workspace.rules_dir / identifier).is_dir():
            raise WorkspaceError(f"{identifier} is in the local registry; disable it instead")
        raise WorkspaceError(f"unknown discovery or candidate: {identifier}")
    artifact = _artifact(candidate_dir)
    if artifact.get("status") == "approved":
        raise WorkspaceError(f"candidate {identifier} is approved; disable its local rule instead")
    artifact["status"] = "rejected"
    artifact["rejected_at"] = clock()
    artifact["updated_at"] = artifact["rejected_at"]
    write_json(candidate_dir / "artifact.json", artifact)
    return "rejected"


def disable_rule(workspace: Workspace, identifier: str, *, clock: Clock = utc_now) -> str:
    directory = workspace.rules_dir / identifier
    if not directory.is_dir():
        raise WorkspaceError(f"unknown local rule: {identifier}")
    artifact = _artifact(directory)
    if artifact.get("status") == "disabled":
        return "disabled"
    if artifact.get("status") != "active":
        raise WorkspaceError(f"local rule {identifier} has invalid status {artifact.get('status')!r}")
    artifact["status"] = "disabled"
    artifact["disabled_at"] = clock()
    artifact["updated_at"] = artifact["disabled_at"]
    write_json(directory / "artifact.json", artifact)
    return "disabled"
