"""Read and write one skill file, as the operator (1.26, #300).

A skill is ``<project>/.claude/skills/<name>/SKILL.md``: text an agent's harness reads and
follows. Nothing is written without a reason and a backup of the old text, never outside the
skills folder or through a link, and every save is recorded.
"""

from __future__ import annotations

import difflib
import hashlib
import importlib.resources
import logging
import os
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from strata import memory_settings
from strata.fleet_config import _fleet_yaml_lock
from strata.skill_folders import _frontmatter_description, _project_root

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore

logger = logging.getLogger(__name__)

#: The largest skill file that is read or written.
MAX_BYTES = 200 * 1024
_NEW_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FILES = ("SKILL.md", "Skill.md")


class SkillRefused(ValueError):
    """A skill that cannot be read or saved.

    *kind*: ``not_found``, ``missing``, ``stale`` or ``invalid``."""

    def __init__(self, message: str, kind: str = "invalid") -> None:
        super().__init__(message)
        self.kind = kind


def text_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _skills_dir(fleet: FleetConfig) -> Path:
    return _project_root(fleet) / ".claude" / "skills"


def _locate(fleet: FleetConfig, name: str) -> tuple[Path, bool]:
    """``(file, exists)`` for skill *name*. Refuses a name that is a path and, for a skill that
    does not exist yet, one outside ``a-z 0-9 -``."""
    skills = _skills_dir(fleet)
    plain = name not in ("", ".", "..") and name == Path(name).name and "\\" not in name
    folder = skills / name
    if plain:
        for file_name in _FILES:
            if (folder / file_name).is_file() or (folder / file_name).is_symlink():
                return folder / file_name, True
    if not plain or not _NEW_NAME.match(name):
        raise SkillRefused(
            f"{name!r} is not a skill name. A new skill's name is lower-case letters, digits "
            "and hyphens."
        )
    return folder / _FILES[0], False


def _unsafe(fleet: FleetConfig, path: Path) -> str | None:
    """Why *path* must not be written, or ``None``."""
    skills = _skills_dir(fleet)
    if path.is_symlink() or path.parent.is_symlink():
        return "This skill is a link to somewhere else, so Strata does not edit it."
    if not path.resolve().is_relative_to(skills.resolve()):
        return "This skill's file is outside the skills folder, so Strata does not edit it."
    return None


def _split(text: str) -> tuple[str | None, str]:
    """``(header lines, body)``; the header is ``None`` when the file has none."""
    match = re.match(r"---\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", text, re.S | re.M)
    if match is None:
        return None, text
    return match.group(1), text[match.end() :]


def _header_state(text: str) -> str:
    header, _ = _split(text)
    if header is None:
        return "broken" if text.startswith("---") else "none"
    try:
        return "ok" if isinstance(yaml.safe_load(header) or {}, dict) else "broken"
    except yaml.YAMLError:
        return "broken"


def _entry(key: str, value: str) -> str:
    return yaml.safe_dump({key: value}, allow_unicode=True, width=10**9)


def _composed(name: str, old: str, description: str, body: str) -> str:
    """*old* with the description and body replaced; every other header line stays as it is."""
    header, old_body = _split(old)
    if old and _header_state(old) == "broken":
        raise SkillRefused("The header can't be read. Edit the whole file instead.")
    said = " ".join(description.split())
    if header is None:
        if not said:
            return body
        named = "" if old else _entry("name", name)
        return f"---\n{named}{_entry('description', said)}---\n{body}"
    if said == _frontmatter_description(old):
        return old[: len(old) - len(old_body)] + body  # the header stays byte for byte
    lines = header.splitlines(keepends=True)
    start = next((i for i, x in enumerate(lines) if x.startswith("description:")), None)
    if start is None:
        lines.append(_entry("description", said))
    else:
        end = start + 1
        while end < len(lines) and (lines[end][:1] in (" ", "\t") or not lines[end].strip()):
            end += 1
        lines[start:end] = [_entry("description", said)]
    header = "".join(lines)
    return f"---\n{header}---\n{body}"


def _current(fleet: FleetConfig, name: str) -> tuple[Path, bytes | None]:
    """The file and its bytes (``None`` for a new skill), refused when it must not be edited."""
    path, exists = _locate(fleet, name)
    why = _unsafe(fleet, path)
    if why is not None:
        raise SkillRefused(why)
    if not exists:
        if path.parent.exists():
            raise SkillRefused(
                f"There is already a folder {name!r} without a SKILL.md; pick another name."
            )
        return path, None
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise SkillRefused("This skill file is over 200 KB; Strata does not edit it.")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise SkillRefused("This is not a text file Strata can edit.") from None
    return path, data


def _new_text(
    name: str, old: str, text: str | None, description: str | None, body: str | None
) -> str:
    if text is None:
        if body is None:
            raise SkillRefused("Give the whole file, or the instructions.")
        text = _composed(name, old, description or "", body)
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise SkillRefused("The file would be over 200 KB, which is the most a skill may be.")
    if _header_state(text) == "broken":
        raise SkillRefused("The header between the --- lines can't be read, so nothing is saved.")
    return text


def _meant(name: str, data: bytes | None, is_new: bool) -> None:
    """Refused when the caller's "new" or "edit" is not what is on disk."""
    if is_new and data is not None:
        raise SkillRefused(f"There is already a skill named {name}. Edit it instead.")
    if not is_new and data is None:
        raise SkillRefused(f"There is no skill named {name}. Add it with New skill.", "missing")


def _changed(data: bytes | None, new: str) -> None:
    if data is not None and data == new.encode("utf-8"):
        raise SkillRefused("Nothing has changed, so nothing is saved.")


def shipped(name: str) -> bool:
    return (importlib.resources.files("strata") / "_skills" / name).is_dir()


def read_skill(fleet: FleetConfig, name: str) -> dict[str, Any]:
    """The skill as it is now. ``editable`` False comes with ``why``."""
    path, exists = _locate(fleet, name)
    if not exists:
        raise SkillRefused(f"There is no skill {name!r}.", "not_found")
    found = {
        "name": name,
        "file": str(path.relative_to(_project_root(fleet))),
        "shipped": shipped(name),
    }
    try:
        _, data = _current(fleet, name)
    except SkillRefused as exc:
        return {**found, "editable": False, "why": str(exc)}
    text = data.decode("utf-8")
    header = _header_state(text)
    return {
        **found,
        "editable": True,
        "header": header,
        "text": text,
        "description": _frontmatter_description(text) if header == "ok" else "",
        "body": _split(text)[1] if header == "ok" else text,
        "base_hash": text_hash(data),
    }


def _who(fleet: FleetConfig, name: str) -> dict[str, list[str]]:
    scopes = fleet.active_scopes()
    return {
        "named": [
            s.name for s in scopes if name in (s.permitted_skills or []) or s.default_skill == name
        ],
        "any_skill": [s.name for s in scopes if s.permitted_skills is None],
    }


def _recent(fleet: FleetConfig, record_store: RecordStore, name: str) -> dict[str, int]:
    """Contributions made under this skill's name in the read window, by scope name."""
    days = memory_settings.read(
        memory_settings.project_config_path(), memory_settings.READ_WINDOW_DAYS
    )
    since = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    rows = record_store._conn.execute(  # noqa: SLF001
        "SELECT contributor_scope_id, COUNT(*) FROM contributions "
        "WHERE contributor_skill = ? AND created_at >= ? GROUP BY contributor_scope_id",
        (name, since),
    ).fetchall()
    names = {s.id: s.name for s in fleet.scopes}
    return {names.get(scope, scope): count for scope, count in rows}


#: Unchanged lines shown around each changed one.
_CONTEXT = 3


def _marked(before: str, after: str) -> tuple[list[list[Any]], list[list[Any]], dict[str, list]]:
    """Each side's lines as ``[text, changed]``, and the line numbers to show around the changes."""
    old, new = before.splitlines(), after.splitlines()
    sides = [[[line, False] for line in old], [[line, False] for line in new]]
    near: list[set[int]] = [set(), set()]
    for tag, *spans in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for side in (0, 1):
            start, end = spans[2 * side], spans[2 * side + 1]
            for i in range(start, end):
                sides[side][i][1] = True
            around = range(max(0, start - _CONTEXT), min(len(sides[side]), end + _CONTEXT))
            near[side].update(around)
    return sides[0], sides[1], {"before": sorted(near[0]), "after": sorted(near[1])}


def preview(
    fleet: FleetConfig,
    record_store: RecordStore,
    name: str,
    *,
    is_new: bool,
    text: str | None = None,
    description: str | None = None,
    body: str | None = None,
) -> dict[str, Any]:
    """What a save would write and who gets it. Writes nothing."""
    _, data = _current(fleet, name)
    _meant(name, data, is_new)
    old = "" if data is None else data.decode("utf-8")
    new = _new_text(name, old, text, description, body)
    _changed(data, new)
    who = _who(fleet, name)
    before, after, near = _marked(old, new)
    notes = []
    if data is None and who["any_skill"]:
        names = ", ".join(who["any_skill"])
        allows = "allows" if len(who["any_skill"]) == 1 else "allow"
        notes.append(f"{names} {allows} any skill, so their agents can use this one right away.")
    if shipped(name):
        notes.append(
            "Shipped with Strata; `strata doctor` and `strata register --diff` will show your "
            "change."
        )
    notes.append("Agents already running may keep the old text until they restart.")
    return {
        "name": name,
        "is_new": data is None,
        "base_hash": "" if data is None else text_hash(data),
        "before": before,
        "after": after,
        "near": near,
        "who": who,
        "recent": _recent(fleet, record_store, name),
        "notes": notes,
    }


def _back_up(fleet: FleetConfig, name: str, data: bytes) -> str:
    root = _project_root(fleet)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = root / ".strata" / "backups" / "skills" / name / f"{stamp}.md"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise SkillRefused(
            f"The old text could not be backed up ({exc}); nothing is saved."
        ) from exc
    return str(path.relative_to(root))


def _write(path: Path, data: bytes) -> None:
    created = not path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        if created:
            path.parent.rmdir()
        raise


def save(
    fleet: FleetConfig,
    record_store: RecordStore,
    name: str,
    *,
    reason: str,
    base_hash: str,
    is_new: bool,
    text: str | None = None,
    description: str | None = None,
    body: str | None = None,
) -> dict[str, Any]:
    """Back up, write and record. *base_hash* is the preview's: a file changed since then is
    refused. A record that fails after the file is written answers ``recorded: False``."""
    reason = reason.strip()
    if not reason:
        raise SkillRefused("A reason is needed.")
    _locate(fleet, name)  # the name is checked before any folder is made for the lock
    lock = _project_root(fleet) / ".strata" / "backups" / "skills.save"
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SkillRefused(
            f"The old text could not be backed up ({exc}); nothing is saved."
        ) from exc
    with _fleet_yaml_lock(lock):
        path, data = _current(fleet, name)
        current = "" if data is None else text_hash(data)
        _meant(name, data, is_new)
        if current != base_hash:
            raise SkillRefused(
                "The file changed since the preview. Preview again; nothing is saved.", "stale"
            )
        old = "" if data is None else data.decode("utf-8")
        written = _new_text(name, old, text, description, body)
        _changed(data, written)
        new = written.encode("utf-8")
        backup = None if data is None else _back_up(fleet, name, data)
        _write(path, new)
    recorded = True
    try:
        record_store.append_skill_edit(
            skill=name,
            action="create" if data is None else "edit",
            reason=reason,
            backup_path=backup,
            before_hash=None if data is None else current,
            after_hash=text_hash(new),
        )
    except Exception:  # the file is written: an error here would invite a second save
        logger.exception("skill %s was saved but not recorded", name)
        recorded = False
    return {"saved": True, "recorded": recorded, "backup": backup}


def edit_views(record_store: RecordStore) -> list[dict[str, Any]]:
    """Each save as a line of "Applied changes"."""
    return [
        {
            "id": f"se_{row['id']}",
            "change_type": "edit_skill",
            "summary": f"Operator {'added' if row['action'] == 'create' else 'edited'} skill "
            f"{row['skill']}: {row['reason']}",
            "proposer_position": "operator",
            "approver_position": "operator",
            "owner_scope_id": None,
            "created_at": row["created_at"],
            "events": [],
            "conflict_lines": [],
        }
        for row in record_store.list_skill_edits()
    ]
