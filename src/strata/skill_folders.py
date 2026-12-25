"""The one skill list (1.26, #299): the folders under the project's ``.claude/skills``, and the
skills fleet.yaml names."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata.memory_settings import project_config_path

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig


def _project_root(fleet: FleetConfig) -> Path:
    """The project the fleet file belongs to, whatever directory this process runs in."""
    path = fleet._path  # noqa: SLF001
    if path is None:
        return Path.cwd()
    folder = path.resolve().parent
    if folder.name == ".strata":
        return folder.parent
    config = project_config_path(folder)
    return folder if config is None else config.parent.parent


def _description(folder: Path) -> str | None:
    """The folder's description; ``None`` when it holds no skill file."""
    for name in ("SKILL.md", "Skill.md"):
        path = folder / name
        if path.is_file():
            head = path.read_text(encoding="utf-8", errors="replace").split("\n---", 1)[0]
            for line in head.splitlines():
                if line.startswith("description:"):
                    return line.partition(":")[2].strip().strip("\"'")
            return ""
    return None


def skills_on_disk(fleet: FleetConfig) -> dict[str, str]:
    """``{name: description}`` for each folder under ``.claude/skills`` that holds a skill."""
    skills_dir = _project_root(fleet) / ".claude" / "skills"
    if not skills_dir.is_dir():
        return {}
    described = {f.name: _description(f) for f in skills_dir.iterdir() if f.is_dir()}
    return {name: text for name, text in described.items() if text is not None}


def skill_list(fleet: FleetConfig) -> dict[str, Any]:
    """``{skills: [{name, description, on_disk, scopes, default_in}], any_skill}``, by name.

    ``scopes`` are those that permit the skill by name, ``default_in`` those that start with it,
    and ``any_skill`` the scopes that name no skills and so allow every one."""
    found = skills_on_disk(fleet)
    scopes = fleet.active_scopes()
    named = {s for scope in scopes for s in (scope.permitted_skills or [])}
    named |= {scope.default_skill for scope in scopes if scope.default_skill}
    return {
        "skills": [
            {
                "name": name,
                "description": found.get(name, ""),
                "on_disk": name in found,
                "scopes": [s.id for s in scopes if name in (s.permitted_skills or [])],
                "default_in": [s.id for s in scopes if s.default_skill == name],
            }
            for name in sorted(found.keys() | named)
        ],
        "any_skill": [s.id for s in scopes if s.permitted_skills is None],
    }


def format_skills(report: dict[str, Any]) -> str:
    """The list as text."""
    lines = []
    for row in report["skills"]:
        notes = [] if row["on_disk"] else ["not on disk"]
        if row["default_in"]:
            notes.append(f"default in {', '.join(row['default_in'])}")
        if row["scopes"]:
            notes.append(f"permitted in {', '.join(row['scopes'])}")
        lines.append(row["name"] + (f"  ({'; '.join(notes)})" if notes else ""))
        if row["description"]:
            lines.append(f"    {row['description']}")
    return "\n".join(lines) if lines else "No skills."
