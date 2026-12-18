"""The one loader for the memory settings in a project's ``.strata/config.toml`` (1.24.0).

Every value an operator might tune is a setting with a documented default, never a constant in
code, and every slice reads its settings through this module. The rules:

- a missing file, section or key is the default;
- a bad value (wrong type, below the minimum, not one of the choices) is rejected with ONE
  warning and the default is used (load-lenient, ADR 0010 D5), so a typo never stops the engine;
- the file is parsed again only when it changes (its mtime and size are the cache key), so a
  value is cheap to read on every judgment;
- environment variables never set these values: one file means every process (each MCP session,
  the CLI, the Console backend) behaves the same.

A slice adds a setting by creating a :class:`SettingSpec` and registering it; ``read`` returns
its value. 1.24.0's first slice adds the loader and no setting of its own.
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

CONFIG_RELATIVE = Path(".strata") / "config.toml"


@dataclass(frozen=True)
class SettingSpec:
    """One setting: its name, the ``[section]`` it lives in, its default and what it accepts."""

    name: str
    section: str
    default: Any
    kind: Literal["int", "bool", "str"]
    minimum: int | None = None
    choices: tuple[str, ...] | None = None


#: Every setting a slice has registered, by name (for the README table and the tests).
REGISTRY: dict[str, SettingSpec] = {}


def register(spec: SettingSpec) -> SettingSpec:
    """Add *spec* to :data:`REGISTRY`; a name is registered once."""
    if spec.name in REGISTRY:
        raise ValueError(f"setting {spec.name!r} is already registered")
    REGISTRY[spec.name] = spec
    return spec


def find_config(start: Path | None = None, *, stop_at: Path | None = None) -> Path | None:
    """The nearest ``.strata/config.toml`` at or above *start* (default: the working directory)."""
    current = (start or Path.cwd()).resolve()
    stop = stop_at.resolve() if stop_at is not None else None
    while True:
        candidate = current / CONFIG_RELATIVE
        if candidate.is_file():
            return candidate
        if current.parent == current or (stop is not None and current == stop):
            return None
        current = current.parent


#: path -> ((mtime_ns, size), parsed table). One entry per config file.
_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}
#: Warnings already given, so a bad value warns once and not on every read.
_WARNED: set[tuple[str, str, str]] = set()


def _warn_once(path: str, what: str, message: str) -> None:
    key = (path, what, message)
    if key not in _WARNED:
        _WARNED.add(key)
        logger.warning(message)


def _table(path: Path) -> dict[str, Any]:
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        _CACHE.pop(key, None)
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        _warn_once(
            key,
            "file",
            f"{path} could not be read ({type(exc).__name__}); every memory setting uses its "
            "default.",
        )
        table = {}
    _CACHE[key] = (stamp, table)
    return table


def _valid(spec: SettingSpec, value: Any) -> bool:  # noqa: ANN401
    if spec.kind == "bool":
        return isinstance(value, bool)
    if spec.kind == "int":
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and (spec.minimum is None or value >= spec.minimum)
        )
    return isinstance(value, str) and (spec.choices is None or value in spec.choices)


def read(config_path: Path | None, spec: SettingSpec) -> Any:  # noqa: ANN401
    """The value of *spec* in *config_path*, or its default."""
    if config_path is None:
        return spec.default
    section = _table(Path(config_path)).get(spec.section)
    if not isinstance(section, dict) or spec.name not in section:
        return spec.default
    value = section[spec.name]
    if _valid(spec, value):
        return value
    limits = ""
    if spec.choices is not None:
        limits += " (one of " + ", ".join(spec.choices) + ")"
    if spec.minimum is not None:
        limits += f" (at least {spec.minimum})"
    _warn_once(
        str(config_path),
        spec.name,
        f"[{spec.section}] {spec.name} in {config_path} is not a valid {spec.kind} setting"
        f"{limits}; using the default {spec.default!r}.",
    )
    return spec.default
