"""The one writer of ``.strata/config.toml``: ``strata config set|unset`` and the Console (#298).

One key's lines are edited; comments, order and every other line stay. The result is parsed again
and written only when the one key is the only difference. An API key is never written.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import tempfile
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strata import file_settings, memory_settings, review_pass
from strata.config_report import is_key_like
from strata.fleet_config import FleetFileLockUnavailable, fleet_file_lock, replace_fleet_bytes
from strata.settings_view import READ_ONLY

_ABSENT = object()


class ConfigWriteError(Exception):
    """A write that was refused; the file is as it was."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def normalise_key(key: str) -> str:
    """``judge.model`` and ``[judge] model`` are the same key."""
    key = key.strip()
    match = re.fullmatch(r"([a-z_]+)\.([a-z0-9_]+)", key)
    return f"[{match[1]}] {match[2]}" if match else key


def _writable(key: str) -> tuple[str, str, Any]:
    """``(section, name, spec)`` of a key that may be written; raises otherwise."""
    if key in READ_ONLY:
        raise ConfigWriteError(f"{key} is read-only here: {READ_ONLY[key].rstrip('.')}.")
    if " [scope " in key:
        scope = key.split(" [scope ", 1)[1].rstrip("]")
        raise ConfigWriteError(
            "A scope's budget is in fleet.yaml: "
            f"strata fleet set {scope} summary_max_words <words>."
        )
    for spec in file_settings.FILE_KEYS:
        if spec.dotted == key:
            return spec.section, spec.key, spec
    for name, spec in memory_settings.REGISTRY.items():
        if f"[{spec.section}] {name}" == key:
            return spec.section, name, spec
    if key == "[freshness] strict":
        return (
            "freshness",
            "strict",
            memory_settings.SettingSpec("strict", "freshness", True, "bool"),
        )
    if key == "[launch] default_harness":
        from strata.agent_apps import APPS

        spec = memory_settings.SettingSpec(
            "default_harness", "launch", None, "str", choices=tuple(APPS)
        )
        return "launch", "default_harness", spec
    raise ConfigWriteError(f"There is no setting {key!r}. `strata config show` lists them.")


def _parse(key: str, spec: Any, text: str) -> Any:  # noqa: ANN401
    """*text* as the TOML value the reader of *spec* uses; raises when it would not."""
    text = text.strip()
    if is_key_like(text):
        raise ConfigWriteError(f"{key}: that looks like an API key, which is never written.")
    kind = spec.kind
    value: Any = text
    try:
        if kind in ("int", "cap") and text != "none":
            value = int(text)
        elif kind in ("float", "seconds"):
            value = float(text)
            value = int(value) if value.is_integer() and kind == "seconds" else value
        elif kind == "bool":
            value = {"true": True, "on": True, "false": False, "off": False}[text.lower()]
        elif kind == "strlist":
            if text.startswith("["):
                value = tomllib.loads(f"v = {text}")["v"]
            else:
                value = [part.strip() for part in text.split(",") if part.strip()]
    except (ValueError, KeyError) as exc:
        hint = "; write none (lower case) for no cap" if kind == "cap" else ""
        raise ConfigWriteError(f"{key} cannot be {text!r}{hint}.") from exc
    if isinstance(spec, memory_settings.SettingSpec):
        ok = memory_settings._valid(spec, value)  # noqa: SLF001
    elif kind == "str":
        ok = bool(value)
    elif kind == "cap":
        ok = value == "none" or (isinstance(value, int) and value >= 0)
    elif kind == "seconds":
        ok = 0 < value < float("inf")
    else:
        ok = value >= spec.minimum
    if not ok:
        raise ConfigWriteError(f"{key} cannot be {text!r}: the engine would not use it.")
    return value


def _toml(value: Any) -> str:  # noqa: ANN401
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(_toml(v) for v in value) + "]"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def _value_end(lines: list[str], start: int) -> int:
    """The line after the value that begins at *start* (an array or string may span lines)."""
    for end in range(start + 1, len(lines) + 1):
        try:
            tomllib.loads("".join(lines[start:end]))
        except tomllib.TOMLDecodeError:
            continue
        return end
    return start + 1


def _trailing_comment(line: str) -> str:
    """The `` # ...`` of a one-line assignment, or ``""``."""
    body = line.rstrip("\r\n")
    for match in re.finditer(r"[ \t]*#", body):
        try:
            if tomllib.loads(body[: match.start()]) == tomllib.loads(body):
                return body[match.start() :]
        except tomllib.TOMLDecodeError:
            continue
    return ""


def _edit(text: str, section: str, name: str, value: Any) -> str:  # noqa: ANN401
    """*text* with ``[section] name`` set to *value*, or removed when *value* is absent."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += newline
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if re.match(rf"\s*\[\s*{re.escape(section)}\s*\]\s*(#.*)?$", line.rstrip("\r\n"))
        ),
        None,
    )
    if header is None:
        if value is _ABSENT:
            return text
        gap = [newline] if lines and lines[-1].strip() else []
        added = [f"[{section}]{newline}", f"{name} = {_toml(value)}{newline}"]
        return "".join(lines + gap + added)
    at, last = None, header
    i = header + 1
    while i < len(lines) and not re.match(r"\s*\[", lines[i]):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        end = _value_end(lines, i)
        if re.match(rf"\s*{re.escape(name)}\s*=", lines[i]):
            at = (i, end)
        last, i = end - 1, end
    if at is None:
        if value is not _ABSENT:
            lines.insert(last + 1, f"{name} = {_toml(value)}{newline}")
        return "".join(lines)
    start, end = at
    if value is _ABSENT:
        del lines[start:end]
    else:
        indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
        comment = _trailing_comment(lines[start]) if end == start + 1 else ""
        lines[start:end] = [f"{indent}{name} = {_toml(value)}{comment}{newline}"]
    return "".join(lines)


def _config_path() -> Path:
    path = memory_settings.project_config_path()
    if path is None:
        raise ConfigWriteError("There is no .strata/config.toml here: run strata register first.")
    return path


def _check_together(path: Path, data: dict) -> None:
    """Refuse a pair of values the engine would set aside together."""
    memory = data.get("memory", {})
    warn = memory.get("directive_warn_words", memory_settings.DIRECTIVE_WARN_WORDS.default)
    alert = memory.get("directive_alert_words", memory_settings.DIRECTIVE_ALERT_WORDS.default)
    if isinstance(warn, int) and isinstance(alert, int) and alert <= warn:
        raise ConfigWriteError(
            f"In {path}, [memory] directive_alert_words ({alert}) must be greater than "
            f"directive_warn_words ({warn})."
        )


def _apply(
    path: Path,
    data: dict,
    text: str,
    section: str,
    name: str,
    value: Any,  # noqa: ANN401
) -> tuple[dict, str]:
    """*data* and *text* with one key changed, checked to be the only difference."""
    wanted = copy.deepcopy(data)
    table = wanted.get(section)
    if value is _ABSENT:
        if not isinstance(table, dict) or name not in table:
            return data, text
        del table[name]
    else:
        if table is None:
            table = wanted[section] = {}
        if isinstance(table, dict):
            table[name] = value
    edited = _edit(text, section, name, value)
    try:
        result = tomllib.loads(edited)
    except tomllib.TOMLDecodeError:
        result = None
    if result != wanted:
        raise ConfigWriteError(
            f"{path} is written in a way this command cannot edit safely (an inline "
            f"table or a dotted key for [{section}]). Edit it by hand."
        )
    if value is not _ABSENT and name.startswith("directive_"):
        _check_together(path, wanted)
    return wanted, edited


def _write(key: str, value: Any) -> Path:  # noqa: ANN401
    return _write_all({key: value})


def _write_all(values: dict[str, Any]) -> Path:
    """Write every ``key: value`` in one replace of the file, or none of them."""
    changes = [(*_writable(key)[:2], value) for key, value in values.items()]
    path = _config_path()
    try:
        with fleet_file_lock(path):  # read, edit and replace as one step
            before = path.read_bytes()
            try:
                text = before.decode("utf-8")
                data = tomllib.loads(text)
            except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
                raise ConfigWriteError(f"{path} cannot be read ({exc}); fix it by hand.") from exc
            wanted, edited = data, text
            for section, name, value in changes:
                wanted, edited = _apply(path, wanted, edited, section, name, value)
            if edited == text:
                return path
            _backup(path, before)
            replace_fleet_bytes(path, edited.encode("utf-8"))
    except FleetFileLockUnavailable as exc:
        raise ConfigWriteError(f"{path} cannot be locked here; edit it by hand.") from exc
    return path


def _backup(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path.with_name(path.name + ".bak"))


def set_setting(key: str, text: str) -> Path:
    """Write ``key = text`` into the project's config file."""
    key = normalise_key(key)
    _, _, spec = _writable(key)
    return _write(key, _parse(key, spec, text))


def set_settings(values: dict[str, str]) -> Path:
    """Write several ``key = text`` together: every value is checked first, then one write."""
    parsed = {}
    for key, text in values.items():
        key = normalise_key(key)
        parsed[key] = _parse(key, _writable(key)[2], text)
    return _write_all(parsed)


@contextlib.contextmanager
def switch_lock(path: Path) -> Iterator[None]:
    """The config file's lock around ``review-pass enable|disable``'s write and act, so that their
    order and the other writers' agree (#319). Where no file lock exists the command runs as it
    did before, without one."""
    lock = fleet_file_lock(path)
    try:
        lock.__enter__()
    except FleetFileLockUnavailable:
        yield
        return
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


@dataclass
class SwitchWrite:
    """What :func:`switch_write` could record."""

    #: Why the change of the switch has no act, or ``None``. Set only when the switch changed.
    unrecorded: str | None = None


def _why(exc: Exception) -> str:
    """A store failure for a warning: the error's class, and the system's text for its error
    number where there is one. Never the error's own message, ``strerror`` or file name: any
    code can set those, and they can carry paths."""
    name = type(exc).__name__
    if isinstance(exc, OSError) and isinstance(exc.errno, int):
        return f"{name}: {os.strerror(exc.errno)}"
    return name


@contextlib.contextmanager
def switch_write(
    open_store: Callable[[], contextlib.AbstractContextManager[Any]],
) -> Iterator[SwitchWrite]:
    """Around a write that can change ``[review_pass] enabled``: read the switch, write, and record
    the operator's act if it changed, all under the config file's lock (#319). Two writers at once
    then record one act for each real change.

    *open_store* is called and entered before the lock is taken: opening can migrate the store,
    which can be slow. A store that can't be opened or written never refuses the setting: the file
    is written, no act is recorded and the result says why."""
    path = _config_path()
    result = SwitchWrite()
    with contextlib.ExitStack() as opened:
        store, failed = None, None
        try:
            store = opened.enter_context(open_store())
        except Exception as exc:  # noqa: BLE001
            failed = _why(exc)
        try:
            with fleet_file_lock(path):  # the write inside enters the same lock again
                was_on = review_pass.switch_is_on()
                yield result
                on = review_pass.switch_is_on()
                if on != was_on:
                    if failed is None:
                        try:
                            review_pass.record_act(store, "enable" if on else "disable", None)
                        except Exception as exc:  # noqa: BLE001
                            failed = _why(exc)
                    result.unrecorded = failed
        except FleetFileLockUnavailable as exc:
            raise ConfigWriteError(f"{path} cannot be locked here; edit it by hand.") from exc


def unset_setting(key: str) -> Path:
    """Take the key out of the file: the next source applies again."""
    return _write(normalise_key(key), _ABSENT)


def copy_from_environment(key: str) -> Path:
    """Write the value the environment or ``.env`` gives *key* into the file."""
    key = normalise_key(key)
    _, _, spec = _writable(key)
    if not isinstance(spec, file_settings.FileKey):
        raise ConfigWriteError(f"{key} has no environment variable to copy.")
    dotenv = file_settings.read_dotenv(memory_settings.resolve_env_file())
    found = file_settings.environment_value(spec, os.environ, dotenv)
    if found is None:
        raise ConfigWriteError(f"Neither the environment nor .env sets {key}.")
    return set_setting(key, found[0])
