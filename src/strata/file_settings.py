"""The settings that 1.26 lets ``.strata/config.toml`` set, beside their environment names.

One registry (:data:`FILE_KEYS`) feeds :class:`strata.settings.Settings`, ``strata config show``,
``strata doctor`` and the README settings table. The rules:

- the file wins only where it has the key: file > environment > ``.env`` > default;
- a bad value is warned about once and the next source is used, never straight to the default;
- ``[judge] base_url`` is the exception (:func:`base_url_from_file`): a shared project file must
  never decide where a user's API key is sent;
- API keys are never read from the file.

This module imports nothing from :mod:`strata.settings`, which builds on it.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values

from strata import memory_settings

# The names the judge's key and address are read from. Settings and the resolver read these
# tuples, so a name added here is read and counted alike. The first spelling wins.
JUDGE_API_KEY_NAMES = ("STRATA_JUDGE_API_KEY", "JUDGE_API_KEY")
ANTHROPIC_API_KEY_NAMES = ("STRATA_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
JUDGE_BASE_URL_NAMES = ("STRATA_JUDGE_BASE_URL", "JUDGE_BASE_URL")

#: Read not by Strata but by the ``anthropic`` client the judge is built on.
#: Custom headers may carry the credential (``Authorization``, ``X-Api-Key``).
CLIENT_ENV_NAMES = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS")

#: Every environment spelling of a judge key. While one of them is set anywhere, the file's
#: ``[judge] base_url`` is ignored.
KEY_ENV_NAMES = JUDGE_API_KEY_NAMES + ANTHROPIC_API_KEY_NAMES

#: Every variable the judge takes a key, token or address from.
JUDGE_ENV_NAMES = KEY_ENV_NAMES + JUDGE_BASE_URL_NAMES + CLIENT_ENV_NAMES


@dataclass(frozen=True)
class FileKey:
    """One file key: the ``[section] key`` and the environment names it was set with before."""

    name: str  # the Settings field, or a name of its own where no field exists
    section: str
    key: str
    env: tuple[str, ...]
    kind: Literal["str", "int", "seconds", "cap"]
    minimum: int = 0
    restart: bool = False
    dotenv: bool = True  # whether the environment names are also read from .env
    field: bool = True  # a Settings field

    @property
    def dotted(self) -> str:
        return f"[{self.section}] {self.key}"


def _int(name: str, section: str, minimum: int, key: str | None = None) -> FileKey:
    return FileKey(name, section, key or name, (f"STRATA_{name.upper()}",), "int", minimum)


#: In the order the README table lists them.
FILE_KEYS: tuple[FileKey, ...] = (
    FileKey(
        "manager_model",
        "judge",
        "model",
        ("STRATA_MANAGER_MODEL", "JUDGE_MODEL"),
        "str",
        restart=True,
    ),
    FileKey(
        "judge_provider",
        "judge",
        "provider",
        ("STRATA_JUDGE_PROVIDER", "JUDGE_PROVIDER"),
        "str",
        restart=True,
    ),
    FileKey(
        "judge_base_url",
        "judge",
        "base_url",
        JUDGE_BASE_URL_NAMES,
        "str",
        restart=True,
    ),
    FileKey(
        "judge_daily_token_cap",
        "judge",
        "daily_token_cap",
        ("STRATA_JUDGE_DAILY_TOKEN_CAP",),
        "cap",
    ),
    _int("judgment_batch_cap", "judge", 1, "batch_cap"),
    FileKey(
        "price_table",
        "judge",
        "price_table",
        ("STRATA_JUDGE_PRICE_TABLE",),
        "str",
        dotenv=False,
        field=False,
    ),
    _int("summary_max_words", "memory", 1),
    _int("publication_max_words", "memory", 1),
    _int("window_verbatim_tail", "memory", 0),
    _int("recency_window_size", "memory", 1),
    _int("implied_purpose_min_words", "memory", 1),
    FileKey(
        "migration_lock_timeout_s",
        "store",
        "migration_lock_timeout_s",
        ("STRATA_MIGRATION_LOCK_TIMEOUT_S",),
        "seconds",
    ),
    _int("record_page_size", "console", 1),
    FileKey(
        "session_idle_window_seconds",
        "freshness",
        "idle_window_seconds",
        ("STRATA_SESSION_IDLE_WINDOW_SECONDS",),
        "int",
        1,
    ),
    FileKey(
        "evaluator_model",
        "freshness",
        "evaluator_model",
        ("STRATA_EVALUATOR_MODEL",),
        "str",
        restart=True,
        dotenv=False,
        field=False,
    ),
)

BY_NAME: dict[str, FileKey] = {k.name: k for k in FILE_KEYS}


_unread = 0


@contextlib.contextmanager
def project_file_unread() -> Iterator[None]:
    """While inside, the project file sets none of these keys and is not opened: for a run that
    must not depend on the directory it was started in (``strata judge-check``)."""
    global _unread
    _unread += 1
    try:
        yield
    finally:
        _unread -= 1


def _table(config_path: Path | None) -> dict[str, Any]:
    return {} if config_path is None or _unread else memory_settings._table(config_path)  # noqa: SLF001


def file_value(spec: FileKey, config_path: Path | None) -> tuple[bool, Any]:
    """``(present, value)`` of *spec* in *config_path*. A bad value is not present: it is warned
    about once, and the caller goes on to the next source. A cap of ``"none"`` is present with the
    value ``None`` (no limit)."""
    section = _table(config_path).get(spec.section)
    if not isinstance(section, dict) or spec.key not in section:
        return False, None
    raw = section[spec.key]
    number = isinstance(raw, int | float) and not isinstance(raw, bool)
    if spec.kind == "str" and isinstance(raw, str) and raw.strip():
        return True, raw.strip()
    if spec.kind == "int" and number and isinstance(raw, int) and raw >= spec.minimum:
        return True, raw
    if spec.kind == "seconds" and number and math.isfinite(raw) and raw > 0:
        return True, min(float(raw), 86400.0)
    if spec.kind == "cap":
        if raw == "none":
            return True, None
        if number and isinstance(raw, int) and raw >= 0:
            return True, raw
    memory_settings._warn_once(  # noqa: SLF001
        str(config_path),
        spec.dotted,
        f"{spec.dotted} = {raw!r} in {config_path} is not a usable value; it is ignored.",
    )
    return False, None


def read_dotenv(path: Path | str | None) -> dict[str, str]:
    """The non-empty assignments of the ``.env`` at *path*; empty when there is none."""
    if path is None or not Path(path).is_file():
        return {}
    return {k: v for k, v in dotenv_values(path).items() if v}


def environment_value(
    spec: FileKey, env: Mapping[str, str], dotenv: Mapping[str, str]
) -> tuple[str, str] | None:
    """``(value, source)`` the environment or ``.env`` gives *spec*, or ``None``."""
    for source, values in (("environment", env), (".env", dotenv if spec.dotenv else {})):
        upper = {k.upper(): v for k, v in values.items()}
        for name in spec.env:
            if upper.get(name):
                return upper[name], f"{source} {name}"
    return None


def _set_names(*sources: Mapping[str, str]) -> set[str]:
    return {k.upper() for source in sources for k, v in source.items() if v}


def _names_a_key_or_address(env: Mapping[str, str], dotenv: Mapping[str, str]) -> bool:
    """Whether the environment or ``.env`` sets a judge key or a judge address."""
    return not _set_names(env, dotenv).isdisjoint(KEY_ENV_NAMES + JUDGE_BASE_URL_NAMES)


def environment_names_a_judge(env: Mapping[str, str]) -> bool:
    """Whether *env* sets anything the judge takes a key, token or address from. When it does,
    the project root's ``.env`` is not read: its key must not meet a token or address from here."""
    return not _set_names(env).isdisjoint(JUDGE_ENV_NAMES)


def base_url_from_file(
    config_path: Path | None, env: Mapping[str, str], dotenv: Mapping[str, str]
) -> str | None:
    """The file's ``[judge] base_url``, only when nothing else names a judge address and no judge
    key is set anywhere. Otherwise ``None``, with one warning naming the ignored address."""
    present, address = file_value(BY_NAME["judge_base_url"], config_path)
    if not present:
        return None
    # Not CLIENT_ENV_NAMES: a token from the environment goes to the file's address.
    if not _names_a_key_or_address(env, dotenv):
        return address
    memory_settings._warn_once(  # noqa: SLF001
        str(config_path),
        "base_url",
        f"[judge] base_url = {address!r} in {config_path} is ignored: it is used only when no "
        "judge key is set and the environment and .env name no judge address.",
    )
    return None


def keys_in_file(config_path: Path | None) -> list[str]:
    """The names of the API keys written in *config_path*, each warned about once and ignored."""
    table = _table(config_path)
    wanted = {n.lower() for n in KEY_ENV_NAMES} | {"api_key"}
    found = [k for k in table if k.lower() in wanted]
    for section, values in table.items():
        if isinstance(values, dict):
            found += [f"[{section}] {k}" for k in values if k.lower() in wanted]
    for name in found:
        memory_settings._warn_once(  # noqa: SLF001
            str(config_path),
            name,
            f"{name} in {config_path} is ignored: an API key is read from the environment or "
            ".env only.",
        )
    return found


def config_value(name: str, config_path: Path | None = None) -> tuple[bool, Any]:
    """:func:`file_value` by name, for the project's config when *config_path* is not given."""
    path = config_path or memory_settings.project_config_path()
    return file_value(BY_NAME[name], path)


def overlay_env(env: Mapping[str, str], config_path: Path | None = None) -> dict[str, str]:
    """*env* with the judge keys of the project file put over it, for a caller that resolves the
    judge from an environment mapping (the freshness evaluator)."""
    path = config_path or memory_settings.project_config_path()
    out = dict(env)
    for name in ("manager_model", "judge_provider", "evaluator_model"):
        spec = BY_NAME[name]
        present, value = file_value(spec, path)
        if present:
            out[spec.env[0]] = value
    address = base_url_from_file(path, env, read_dotenv(memory_settings.resolve_env_file()))
    if address is not None:
        out[BY_NAME["judge_base_url"].env[0]] = address
    return out
