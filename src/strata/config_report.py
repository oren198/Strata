"""Every setting in effect, with where it comes from: ``strata config show``, ``strata doctor``
and ``strata start`` read these rows. Reads only. A key's value is never in a row."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from strata import file_settings, memory_settings
from strata.fleet_config import FleetConfig
from strata.judge_usage import configured_daily_token_cap
from strata.project_config import (
    load_project_config,
    read_console_settings,
    read_default_harness,
    read_freshness_strict,
    resolve_storage_paths,
)
from strata.scope_settings import scope_setting
from strata.settings import Settings

_PATH_ENV = {
    "db": ("db_path", "STRATA_DB_PATH"),
    "fleet_yaml": ("fleet_yaml_path", "STRATA_FLEET_CONFIG"),
    "summaries_dir": ("summaries_dir", "STRATA_SUMMARIES_DIR"),
}
NO_LIMIT = "none (no limit)"
HIDDEN = "hidden"
_KEY_SHAPE = re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")


def is_key_like(text: str) -> bool:
    """Whether *text* has the shape of an API key, or holds a key set in the environment or .env."""
    dotenv = file_settings.read_dotenv(memory_settings.resolve_env_file())
    keys = [
        source.get(name) for source in (os.environ, dotenv) for name in file_settings.KEY_ENV_NAMES
    ]
    return bool(_KEY_SHAPE.search(text)) or any(k and len(k) >= 8 and k in text for k in keys)


def _shown(value: Any) -> str:  # noqa: ANN401
    if value is None:
        return "not set"
    if is_key_like(str(value)):
        return f"{HIDDEN} (it looks like an API key)"
    # an address may carry credentials before the host
    return re.sub(r"(://)[^/@\s]+@", r"\1***@", str(value))


def _row(key: str, value: Any, source: str, **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"key": key, "value": _shown(value), "source": source, "ignored": None, **extra}


def _file_key_row(
    spec: file_settings.FileKey,
    settings: Settings,
    path: Path | None,
    dotenv: dict[str, str],
) -> dict[str, Any]:
    present, from_file = file_settings.file_value(spec, path)
    env = file_settings.environment_value(spec, os.environ, dotenv)
    note = None
    ignored_address = (
        spec.name == "judge_base_url"
        and present
        and file_settings.base_url_from_file(path, os.environ, dotenv) is None
    )
    if ignored_address:
        present, note = False, f"the file's {_shown(from_file)} is ignored"
    source = "file" if present else env[1] if env else "default"
    if spec.name == "judge_daily_token_cap":
        value = configured_daily_token_cap()
        value = NO_LIMIT if value is None else value
    elif spec.field:
        value = getattr(settings, spec.name)
    else:
        value = from_file if present else env[0] if env else None
    ignored = None
    if present and env:
        ignored = f"{env[1]}={_shown(env[0])}"
    return _row(spec.dotted, value, source, ignored=ignored, note=note, name=spec.name)


def batch_cap_notice() -> str | None:
    """#317: what start, doctor and ``config show`` say when ``batch_cap`` is above 1."""
    from strata.settings import Settings  # noqa: PLC0415

    try:
        cap = Settings().judgment_batch_cap
    except Exception:  # noqa: BLE001 — a bad value is reported by the settings readers
        return None
    if cap <= 1:
        return None
    return (
        f"batch_cap = {cap} has no effect in this version, because batches made more mistakes "
        "(#317): every contribution is judged alone. The catch-up after an input changes still "
        "judges a scope's pending change notices together; its accuracy hasn't been measured "
        "yet (#144)."
    )


def rows() -> list[dict[str, Any]]:
    """One row per setting, for the project of the working directory."""
    path = memory_settings.project_config_path()
    project = load_project_config()
    settings = Settings()
    dotenv = file_settings.read_dotenv(memory_settings.resolve_env_file())
    out = [_file_key_row(spec, settings, path, dotenv) for spec in file_settings.FILE_KEYS]

    paths = resolve_storage_paths(settings, project=project)
    for key, (attr, env_name) in _PATH_ENV.items():
        set_in_env = bool(os.environ.get(env_name) or dotenv.get(env_name))
        source = "file" if project else env_name if set_in_env else "default"
        ignored = (
            f"{env_name} (a project config fixes the paths)" if project and set_in_env else None
        )
        value = getattr(paths, "fleet_yaml_path" if attr == "fleet_yaml_path" else attr)
        out.append(_row(key, value, source, ignored=ignored))

    root = None if project is None else project.project_root
    from strata.freshness import STRICT_MODE_ENV, strict_enabled  # noqa: PLC0415

    in_file = None if root is None else read_freshness_strict(root)
    override = os.environ.get(STRICT_MODE_ENV, "").strip()
    overridden = override in ("0", "1")
    out.append(
        _row(
            "[freshness] strict",
            strict_enabled(dict(os.environ), root),
            STRICT_MODE_ENV if overridden else "file" if in_file is not None else "default",
            note=(
                f"overridden by {STRICT_MODE_ENV}" if overridden and in_file is not None else None
            ),
        )
    )
    try:
        console = {} if root is None else read_console_settings(root)
    except ValueError:
        console = {}
    for key in ("require_token", "accept_network_risk"):
        source = "file" if key in console else "default"
        out.append(_row(f"[console] {key}", console.get(key, False), source))
    harness = None if root is None else read_default_harness(root)
    out.append(_row("[launch] default_harness", harness, "file" if harness else "default"))

    table = file_settings._table(path)  # noqa: SLF001
    for name, spec in sorted(memory_settings.REGISTRY.items(), key=lambda i: (i[1].section, i[0])):
        value = memory_settings.read(path, spec)
        section = table.get(spec.section)
        source = "file" if isinstance(section, dict) and name in section else "default"
        out.append(_row(f"[{spec.section}] {name}", value, source))

    for label, names in (
        ("judge API key", file_settings.KEY_ENV_NAMES[:2]),
        ("Anthropic API key", file_settings.KEY_ENV_NAMES[2:]),
    ):
        where = next((f"environment {n}" for n in names if os.environ.get(n)), None)
        where = where or next((f".env {n}" for n in names if dotenv.get(n)), None)
        out.append(_row(label, "set" if where else "not set", where or "not set"))
    out += _scope_rows(paths.fleet_yaml_path, settings)
    return out


def _scope_rows(fleet_yaml_path: str, settings: Settings) -> list[dict[str, Any]]:
    """The word budget each active scope is judged with (#306). No rows when the fleet file
    cannot be loaded: ``strata doctor`` reports that."""
    try:
        fleet = FleetConfig.load(Path(fleet_yaml_path))
    except Exception:  # noqa: BLE001 — the settings above must still print
        return []
    fleet_set = "summary_max_words" in settings.model_fields_set
    out = []
    for scope in fleet.active_scopes():
        value, source = scope_setting(
            scope, "summary_max_words", settings.summary_max_words, fleet_set=fleet_set
        )
        out.append(_row(f"[memory] summary_max_words [scope {scope.id}]", value, source))
    return out


def format_rows(table: list[dict[str, Any]]) -> str:
    lines = []
    for row in table:
        line = f"{row['key']} = {row['value']}  ({row['source']})"
        if row.get("ignored"):
            line += f"; ignored: {row['ignored']}"
        if row.get("note"):
            line += f"; {row['note']}"
        lines.append(line)
    return "\n".join(lines)


def judge_lines() -> list[str]:
    """What ``strata start`` prints: the model, provider and daily cap in use, with sources."""
    by_name = {r.get("name"): r for r in rows()}
    wanted = (
        ("Judge model", "manager_model"),
        ("Judge provider", "judge_provider"),
        ("Judge daily token cap", "judge_daily_token_cap"),
    )
    return [f"{label}: {by_name[n]['value']} ({by_name[n]['source']})" for label, n in wanted]


def file_key_notes() -> list[str]:
    """For ``strata doctor``: each file key in force with what it overrides, and each one the
    engine ignores. One line per key."""
    path = memory_settings.project_config_path()
    notes = []
    for row in rows():
        if "name" not in row:
            continue
        if row["source"] == "file":
            over = f"; overrides {row['ignored']}" if row["ignored"] else ""
            notes.append(f"{row['key']} = {row['value']} is read from the config file{over}")
        elif row.get("note"):
            notes.append(f"{row['key']}: {row['note']}")
    notes += [f"{name} is ignored: keys are not read from the file" for name in
              file_settings.keys_in_file(path)]  # fmt: skip
    return notes
