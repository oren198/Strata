"""Generate the CLI reference, MCP tools, and Settings pages directly from Strata's code.

Each generator reads the live registry or parser and returns deterministic Markdown lines with
a ``<!-- description: ... -->`` comment, as the rest of the site does (``website/docs_build.py``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SRC = str(ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

#: Site paths for the three code-generated reference pages.
CLI_PAGE = "cli-reference.md"
MCP_PAGE = "mcp-tools.md"
SETTINGS_PAGE = "settings.md"
GENERATED_PAGES = (CLI_PAGE, MCP_PAGE, SETTINGS_PAGE)


def _cell(text: str) -> str:
    """Escape a string for a single Markdown table cell."""
    collapsed = " ".join(str(text).split())
    return collapsed.replace("|", "\\|")


def _rst_to_md(text: str) -> str:
    """Turn RST double-backtick spans into Markdown code spans."""
    return re.sub(r"``([^`]+)``", r"`\1`", text)


def _code(text: str) -> str:
    """Wrap *text* in an inline Markdown code span, escaping backticks if needed."""
    s = str(text)
    if "`" not in s:
        return f"`{s}`"
    return f"`` {s} ``"


def _format_default(value: Any) -> str:
    """Format a default value deterministically for a table cell."""
    if value is None or value is argparse.SUPPRESS:
        return "—"
    if isinstance(value, bool):
        return _code(str(value))
    if isinstance(value, (list, tuple)):
        if not value:
            return _code("[]")
        return _code(json.dumps(list(value), ensure_ascii=False))
    return _code(str(value))


# ---------------------------------------------------------------------------
# 1. CLI reference (from src/strata/__main__.py)
# ---------------------------------------------------------------------------


def _visible_actions(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    """Non-subparser actions whose help is not suppressed."""
    return [
        action
        for action in parser._actions
        if not isinstance(action, argparse._SubParsersAction) and action.help != argparse.SUPPRESS
    ]


def _action_label(action: argparse.Action) -> str:
    """How an option or positional argument appears in the table."""
    if action.option_strings:
        metavar = ""
        if action.nargs != 0:
            raw = action.metavar
            if isinstance(raw, tuple):
                metavar = " " + " ".join(raw)
            elif raw is not None:
                metavar = f" {raw}"
            else:
                metavar = f" {action.dest.upper()}"
        return ", ".join(_code(f"{flag}{metavar}") for flag in action.option_strings)
    name = action.metavar if isinstance(action.metavar, str) else action.dest
    return _code(name)


def _action_default(action: argparse.Action) -> str:
    if isinstance(action, (argparse._HelpAction, argparse._VersionAction)):
        return "—"
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        return _format_default(action.default)
    if action.default is None or action.default is argparse.SUPPRESS:
        return "—"
    return _format_default(action.default)


def _action_help(action: argparse.Action) -> str:
    text = (action.help or "").replace("%%", "%")
    parts = [text.strip()] if text.strip() else []
    if action.choices is not None:
        choices = ", ".join(_code(str(c)) for c in action.choices)
        parts.append(f"Choices: {choices}.")
    if getattr(action, "required", False) and action.option_strings:
        parts.append("Required.")
    return _cell(" ".join(parts)) if parts else "—"


def _options_table(actions: list[argparse.Action]) -> list[str]:
    if not actions:
        return ["No options.", ""]
    lines = [
        "| Option / argument | Default | Description |",
        "| --- | --- | --- |",
    ]
    for action in actions:
        lines.append(
            f"| {_action_label(action)} | {_action_default(action)} | {_action_help(action)} |"
        )
    lines.append("")
    return lines


def _walk_subcommands(
    parser: argparse.ArgumentParser,
    prefix: tuple[str, ...] = (),
) -> list[tuple[tuple[str, ...], str, argparse.ArgumentParser]]:
    """Every visible subcommand in parser registration order."""
    out: list[tuple[tuple[str, ...], str, argparse.ArgumentParser]] = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        visible = {
            c.dest: (c.help or "") for c in action._choices_actions if c.help != argparse.SUPPRESS
        }
        for name, sub in action.choices.items():
            if name not in visible:
                continue
            path = (*prefix, name)
            out.append((path, visible[name], sub))
            out.extend(_walk_subcommands(sub, path))
    return out


def cli_reference_lines(parser: argparse.ArgumentParser | None = None) -> list[str]:
    """Generate the Markdown lines for ``cli-reference.md``."""
    if parser is None:
        from strata.__main__ import _build_parser  # noqa: PLC0415

        parser = _build_parser()

    lines = [
        "# CLI reference",
        "",
        "<!-- description: Every strata CLI command and option, from the argument parser. -->",
        "",
        "Every visible `strata` command and option, generated from `src/strata/__main__.py`.",
        "",
        "## `strata`",
        "",
    ]
    if parser.description:
        lines += [" ".join(parser.description.split()), ""]
    lines += _options_table(_visible_actions(parser))

    for path, help_text, sub in _walk_subcommands(parser):
        cmd = "strata " + " ".join(path)
        lines.append(f"## `{cmd}`")
        lines.append("")
        summary = (sub.description or help_text or "").strip()
        if summary:
            lines.append(" ".join(summary.split()))
            lines.append("")
        lines += _options_table(_visible_actions(sub))

    return lines


# ---------------------------------------------------------------------------
# 2. MCP tools (from src/strata/mcp/server.py)
# ---------------------------------------------------------------------------


def _schema_type(prop: dict[str, Any]) -> str:
    """Human-readable type string from a JSON Schema property dict."""
    if "enum" in prop:
        return " | ".join(json.dumps(v) for v in prop["enum"])
    if "anyOf" in prop:
        parts = [_schema_type(sub) for sub in prop["anyOf"]]
        return " | ".join(dict.fromkeys(parts))
    kind = prop.get("type", "any")
    if kind == "array" and isinstance(prop.get("items"), dict):
        return f"array[{_schema_type(prop['items'])}]"
    return str(kind)


def _clean_tool_description(text: str) -> list[str]:
    """Clean a tool docstring for MyST Markdown without introducing top-level headings."""
    out: list[str] = []
    for raw in text.strip().splitlines():
        line = raw.rstrip()
        if line.startswith("#"):
            hashes, _, rest = line.partition(" ")
            line = "#" * min(len(hashes) + 3, 6) + (" " + rest if rest else "")
        out.append(line)
    return out


def _arg_docs(description: str) -> dict[str, str]:
    """Parameter descriptions from a tool docstring's Args section, when the schema has none."""
    found: dict[str, str] = {}
    lines = description.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "Args:"), None)
    if start is None:
        return found
    current: str | None = None
    chunks: list[str] = []

    def flush() -> None:
        if current is not None:
            found[current] = " ".join(chunks).strip()

    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith((" ", "\t")):
            break
        match = re.match(r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", line)
        if match:
            flush()
            current = match.group(1)
            chunks = [match.group(2).strip()]
        elif current is not None and line.strip():
            chunks.append(line.strip())
    flush()
    return found


def mcp_tools_lines(tools: list[Any] | None = None) -> list[str]:
    """Generate the Markdown lines for ``mcp-tools.md``."""
    if tools is None:
        from strata.mcp.server import mcp  # noqa: PLC0415

        tools = asyncio.run(mcp.list_tools())

    lines = [
        "# MCP tools",
        "",
        "<!-- description: Every Strata MCP server tool, with its description and parameters. -->",
        "",
        "Every tool exposed by the Strata MCP server, generated from `src/strata/mcp/server.py`.",
        "",
    ]
    for tool in tools:
        lines.append(f"## `{tool.name}`")
        lines.append("")
        desc = (tool.description or "").strip()
        if desc:
            lines += _clean_tool_description(_rst_to_md(desc))
            lines.append("")
        schema = tool.inputSchema or {}
        props: dict[str, dict[str, Any]] = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        lines.append("### Parameters")
        lines.append("")
        if not props:
            lines += ["No parameters.", ""]
            continue
        lines += [
            "| Parameter | Type | Required | Default | Description |",
            "| --- | --- | --- | --- | --- |",
        ]
        for param_name, prop in props.items():
            ptype = _cell(_code(_schema_type(prop)))
            req = "yes" if param_name in required else "no"
            default = _cell(_format_default(prop["default"]) if "default" in prop else "—")
            pdesc = _cell(
                _rst_to_md(prop.get("description") or _arg_docs(desc).get(param_name) or "—")
            )
            lines.append(f"| {_code(param_name)} | {ptype} | {req} | {default} | {pdesc} |")
        lines.append("")

    return lines


# ---------------------------------------------------------------------------
# 3. Settings (from settings.py, file_settings.py, memory_settings.py,
#    settings_view.py, and scope_settings.OVERRIDABLE)
# ---------------------------------------------------------------------------


def _setting_constraints(spec: Any) -> str:
    parts: list[str] = []
    kind = getattr(spec, "kind", None)
    if kind:
        parts.append(f"type: {kind}")
    minimum = getattr(spec, "minimum", None)
    if minimum is not None and kind not in ("str",):
        parts.append(f"min: {minimum}")
    maximum = getattr(spec, "maximum", None)
    if maximum is not None:
        parts.append(f"max: {maximum}")
    choices = getattr(spec, "choices", None)
    if choices:
        parts.append("choices: " + ", ".join(str(c) for c in choices))
    if getattr(spec, "restart", False):
        parts.append("restart required")
    return "; ".join(parts)


def _settings_env_for_field(field_name: str, field: Any, prefix: str) -> tuple[str, ...]:
    alias = field.validation_alias
    if alias is None:
        return ((prefix + field_name).upper(),)
    choices = getattr(alias, "choices", None)
    if choices is not None:
        return tuple(str(c) for c in choices)
    return (str(alias),)


def settings_lines(
    *,
    registry: dict[str, Any] | None = None,
    file_keys: tuple[Any, ...] | None = None,
    settings_cls: type[Any] | None = None,
    titles: dict[str, tuple[str, str, str]] | None = None,
    overridable: dict[str, Any] | None = None,
) -> list[str]:
    """Generate the Markdown lines for ``settings.md``."""
    from strata import (  # noqa: PLC0415
        config_report,
        file_settings,
        memory_settings,
        scope_settings,
        settings_view,
    )
    from strata.settings import Settings  # noqa: PLC0415

    registry = memory_settings.REGISTRY if registry is None else registry
    file_keys = file_settings.FILE_KEYS if file_keys is None else file_keys
    settings_cls = Settings if settings_cls is None else settings_cls
    titles = settings_view.TITLES if titles is None else titles
    overridable = scope_settings.OVERRIDABLE if overridable is None else overridable

    prefix = settings_cls.model_config.get("env_prefix", "")
    fk_by_dotted = {fk.dotted: fk for fk in file_keys}
    fk_field_names = {fk.name for fk in file_keys if fk.field}
    reg_by_dotted = {f"[{spec.section}] {name}": (name, spec) for name, spec in registry.items()}

    ordered_keys: list[str] = list(titles.keys())
    for dotted in [*fk_by_dotted, *reg_by_dotted]:
        if dotted not in titles:
            ordered_keys.append(dotted)

    special_fields = {
        "db": "db_path",
        "summaries_dir": "summaries_dir",
        "fleet_yaml": "fleet_yaml_path",
        "judge API key": "judge_api_key",
        "Anthropic API key": "anthropic_api_key",
    }
    covered_fields = set(fk_field_names) | set(special_fields.values())
    extra_fields = [name for name in settings_cls.model_fields if name not in covered_fields]

    groups: dict[str, list[tuple[str, str, str, str, str]]] = {}

    def add_row(
        group: str,
        setting_name: str,
        where: str,
        default: str,
        env_names: tuple[str, ...],
        description: str,
    ) -> None:
        env_cell = ", ".join(_code(e) for e in env_names) if env_names else "—"
        groups.setdefault(group, []).append(
            (setting_name, where, default, env_cell, _cell(description))
        )

    for key in ordered_keys:
        group, title, unit = titles.get(key, ("Other", key, ""))
        desc_parts = [title]
        if unit:
            desc_parts.append(f"({unit})")

        if key in fk_by_dotted:
            fk = fk_by_dotted[key]
            where = f"`.strata/config.toml` `[{fk.section}]`"
            if fk.kind == "cap":
                default = _code(config_report.NO_LIMIT)
            elif fk.field and fk.name in settings_cls.model_fields:
                default = _format_default(settings_cls.model_fields[fk.name].default)
            else:
                default = "not set"
            constraints = _setting_constraints(fk)
            if constraints:
                desc_parts.append(f"[{constraints}]")
            add_row(group, _code(fk.key), where, default, fk.env, " ".join(desc_parts))
        elif key in reg_by_dotted:
            name, spec = reg_by_dotted[key]
            where = f"`.strata/config.toml` `[{spec.section}]`"
            default = _format_default(spec.default)
            constraints = _setting_constraints(spec)
            if constraints:
                desc_parts.append(f"[{constraints}]")
            add_row(group, _code(name), where, default, (), " ".join(desc_parts))
        elif key in special_fields:
            field_name = special_fields[key]
            field = settings_cls.model_fields.get(field_name)
            env_names = _settings_env_for_field(field_name, field, prefix) if field else ()
            if "API key" in key:
                where = "environment / `.env`"
                default = "not set"
            else:
                where = "`.strata/config.toml` (top level)"
                default = _format_default(field.default) if field else "not set"
            label = {
                "db_path": "db",
                "summaries_dir": "summaries_dir",
                "fleet_yaml_path": "fleet_yaml",
            }.get(field_name, field_name)
            add_row(group, _code(label), where, default, env_names, " ".join(desc_parts))
        else:
            if key.startswith("[") and "] " in key:
                sec, _, name = key[1:].partition("] ")
                where = f"`.strata/config.toml` `[{sec}]`"
                label = _code(name)
            else:
                where = "`.strata/config.toml`"
                label = _code(key)
            default_val = {
                "[freshness] strict": _code("True"),
                "[console] require_token": _code("False"),
                "[console] accept_network_risk": _code("False"),
                "[console] allowed_hosts": "this machine",
            }.get(key, "not set")
            env_names = (
                ("STRATA_CONSOLE_ALLOWED_HOSTS",) if key == "[console] allowed_hosts" else ()
            )
            add_row(group, label, where, default_val, env_names, " ".join(desc_parts))

    for field_name in extra_fields:
        field = settings_cls.model_fields[field_name]
        env_names = _settings_env_for_field(field_name, field, prefix)
        desc = field.description or field_name
        add_row(
            "Other",
            _code(field_name),
            "environment / `.env`",
            _format_default(field.default),
            env_names,
            desc,
        )

    lines = [
        "# Settings",
        "",
        "<!-- description: Every Strata operator setting, with its default, file and section. -->",
        "",
        "Every operator setting, generated directly from `src/strata/settings.py`, "
        "`src/strata/file_settings.py`, `src/strata/memory_settings.py`, and "
        "`src/strata/scope_settings.py`.",
        "",
        "Where both exist, `.strata/config.toml` takes precedence over environment variables "
        "and `.env`, except for API keys (environment/`.env` only) and `[judge] base_url` "
        "when a judge API key is set in the environment.",
        "",
    ]

    for group, rows in groups.items():
        lines.append(f"## {group}")
        lines.append("")
        lines += [
            "| Setting | File / section | Default | Environment | Description |",
            "| --- | --- | --- | --- | --- |",
        ]
        for setting_name, where, default, env_cell, desc in rows:
            lines.append(f"| {setting_name} | {where} | {default} | {env_cell} | {desc} |")
        lines.append("")

    lines += [
        "## Per-scope overrides",
        "",
        "Settings a scope may override in `fleet.yaml` under `scopes[].settings` "
        "(`src/strata/scope_settings.py`, `OVERRIDABLE`).",
        "",
        "| Setting | File / section | Minimum | Warn above | Description |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, override in overridable.items():
        dotted = f"[memory] {name}"
        _, title, unit = titles.get(dotted, ("", name, ""))
        desc = f"{title} ({unit})" if unit else title
        lines.append(
            f"| {_code(name)} | `fleet.yaml` `scopes[].settings` | "
            f"{_code(str(override.minimum))} | {_code(str(override.warn_above))} | "
            f"{_cell(desc)} |"
        )
    lines.append("")

    return lines


def generated_pages() -> dict[str, list[str]]:
    """Return ``{site path: Markdown lines}`` for all three code-generated reference pages."""
    return {
        CLI_PAGE: cli_reference_lines(),
        MCP_PAGE: mcp_tools_lines(),
        SETTINGS_PAGE: settings_lines(),
    }
