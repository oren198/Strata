"""The Strata memory provider for Hermes Agent.

It reads a perspective and writes ONLY through the tools the agent calls (``tools.py``): the
judged contribute tool among them. Every lifecycle hook that would copy a transcript into
memory (``sync_turn``, ``on_session_end``, ``on_memory_write`` and the rest) is inherited from the
ABC as a no-op on purpose: automatic transcript sync would bypass the judge. The perspective is
delivered through ``queue_prefetch`` / ``prefetch`` from a cache, so a turn never waits on the
server, which may be waiting on the scope lock.

Scope and skill come from the profile's environment (``STRATA_AGENT_SCOPE``,
``STRATA_AGENT_SKILL``); ``STRATA_AGENT_SESSION_ID`` is never set, so the server derives the
session from this process. Nothing here imports Strata: the engine runs in ``strata-mcp``.

Profile settings are read the way Hermes 0.23.3 reads a profile's secrets, NOT from
``os.environ``: for a named profile the profile ``.env`` lives in the profile's SECRET SCOPE
(``agent.secret_scope.get_secret``, which ``plugins/memory/retaindb`` and ``byterover`` use for the
same purpose), and ``os.environ`` is the launch profile's. The values are resolved once, from
``initialize(hermes_home=...)`` (the multiplexing contract in ``agent/memory_provider.py``: bind
from ``hermes_home`` and the scoped secrets read during ``initialize``, keep the binding on the
instance), and passed to the ``strata-mcp`` subprocess explicitly.
"""

from __future__ import annotations

import getpass
import json
import logging
import os
import shlex
import sys
import threading
from pathlib import Path
from typing import Any

from agent.memory_provider import MemoryProvider, RecallStatus, spawn_context_thread

from . import engine, tools
from .client import UNBOUND, UNREACHABLE, StrataClient, StrataError

logger = logging.getLogger(__name__)

COMMAND_ENV = "STRATA_MCP_COMMAND"
PROJECT_ENV = "STRATA_PROJECT_DIR"
# advanced: a different exact pin (a mirror, a local build)
ENGINE_ENV = "STRATA_ENGINE_REQUIREMENT"
JUDGE_KEY_ENV = "STRATA_JUDGE_API_KEY"  # the profile-side name; the engine reads JUDGE_API_KEY
ENGINE_JUDGE_ENV = "JUDGE_API_KEY"
#: The ONLY names copied from the Hermes process environment into the engine subprocess (catalog
#: review of 1.23.0: an allowlist, not a filter). Everything else, provider and platform
#: credentials, Hermes's own PYTHONPATH and VIRTUAL_ENV, launch-profile STRATA_* settings, stays
#: out.
_RUNTIME_ENV_NAMES = frozenset(
    {
        # the process basics (mcp's stdio client adds its own default set on top of this one)
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "TERM",
        # text encoding for the engine's file reads
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        # the engine writes temp files (mkstemp)
        "TMPDIR",
        # httpx reaches the judge through the machine's proxy
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
        # httpx's trust store, for corporate CAs
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    }
)
# Not on the list, on purpose:
# - XDG_* and TZ: the MCP server path reads neither.
# - REQUESTS_CA_BUNDLE and CURL_CA_BUNDLE: only pip and requests read them, never the engine.
# - ANTHROPIC_* and every other provider name: a judge key reaches the engine only as
#   JUDGE_API_KEY, from this profile's own settings.

KEY_FROM_ENV = "STRATA_JUDGE_KEY_FROM"
MODEL_ENV = "STRATA_JUDGE_MODEL"
#: The profile settings passed on to the engine as JUDGE_*: (engine name, plain name, STRATA_ name).
#: The STRATA_ spelling wins when both are set.
_JUDGE_PASSTHROUGH = (
    ("JUDGE_MODEL", "JUDGE_MODEL", "STRATA_JUDGE_MODEL"),
    ("JUDGE_BASE_URL", "JUDGE_BASE_URL", "STRATA_JUDGE_BASE_URL"),
    ("JUDGE_PROVIDER", "JUDGE_PROVIDER", "STRATA_JUDGE_PROVIDER"),
)
#: STRATA_JUDGE_KEY_FROM=<provider>: the key the user added with ``hermes model``, read through the
#: profile's secret scope, and the address that goes with it.
_SHARED_KEYS = {
    "anthropic": ("ANTHROPIC_API_KEY", "https://api.anthropic.com"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api"),
}
#: Logins are never shared. These are only tested for being non-empty, never used or logged.
_NO_SHARING = frozenset({"", "project", "key"})
_LOGIN_NAMES = ("ANTHROPIC_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
_UNTOUCHED = "Hermes built-in memory is untouched."


SCOPE_ENV = "STRATA_AGENT_SCOPE"
SKILL_ENV = "STRATA_AGENT_SKILL"


def _read(name: str, hermes_home: str | None = None) -> str:
    """One profile setting, through Hermes's secret scope (catalog rule 11): ``get_secret`` is the
    profile's ``.env`` for a named profile and ``os.environ`` for the default one. This plugin never
    reads a ``.env`` file itself. ``os.environ`` is read directly ONLY where Hermes' secret scope is
    not importable (the provider's own test run). ``hermes_home`` is kept for the signature."""
    try:
        from agent.secret_scope import UnscopedSecretError, get_secret  # noqa: PLC0415
    except ImportError:
        return os.environ.get(name, "").strip()
    try:
        value = get_secret(name, "")
    except UnscopedSecretError:
        value = ""  # multiplexing with no scope bound: never fall back to the launch environ
    except Exception:  # noqa: BLE001 - a settings read must never raise into Hermes
        value = ""
    return str(value or "").strip()


def _split_command(text: str) -> list[str]:
    return shlex.split(text.strip()) if text.strip() else []


def _resolvable(command: list[str]) -> bool:
    return bool(command) and (os.access(command[0], os.X_OK) or Path(command[0]).is_file())


def render_perspective(data: dict[str, Any]) -> str:
    """The perspective as plain text for the model: what binds, then the scope's own context."""
    lines = [f"Strata memory for scope {data.get('scope_id', '?')}:"]
    for layer in data.get("layers", []):
        scope_id = layer.get("scope_id", "?")
        directives = list(layer.get("directives") or [])
        summary = layer.get("summary") or {}
        directives += list(summary.get("directives") or [])
        for directive in directives:
            lines.append(f"- [{scope_id}] binding: {directive.get('content', '')}")
        context = (summary.get("context") or "").strip()
        if context:
            lines.append(f"- [{scope_id}] context: {context}")
    return "\n".join(lines)


class StrataMemoryProvider(MemoryProvider):
    def __init__(self) -> None:
        self._client: StrataClient | None = None
        self._session_id = ""
        self._init_error: StrataError | None = None
        self._lock = threading.Lock()
        self._cache = ""
        self._directives = 0
        self._refreshing = False
        self._again = False
        # the profile binding: resolved by initialize() (or lazily for is_available) and kept here
        self._hermes_home: str | None = None
        self._bound: dict[str, str] | None = None

    # -- identity and availability ----------------------

    @property
    def name(self) -> str:
        return "strata"

    def _settings(self) -> dict[str, str]:
        """The profile's Strata settings: the binding ``initialize`` made, else a fresh read."""
        if self._bound is not None:
            return self._bound
        return self._resolve(self._hermes_home)

    @staticmethod
    def _resolve(hermes_home: str | None) -> dict[str, str]:
        return {
            "scope": _read(SCOPE_ENV, hermes_home),
            "skill": _read(SKILL_ENV, hermes_home),
            "project": _read(PROJECT_ENV, hermes_home),
            "command": _read(COMMAND_ENV, hermes_home),
            "engine": _read(ENGINE_ENV, hermes_home) or engine.ENGINE_REQUIREMENT,
            "judge_key": _read(JUDGE_KEY_ENV, hermes_home),
            "key_from": _read(KEY_FROM_ENV, hermes_home).lower(),
            **{
                engine_name: _read(strata_name, hermes_home) or _read(plain, hermes_home)
                for engine_name, plain, strata_name in _JUDGE_PASSTHROUGH
            },
        }

    def _scope(self) -> str:
        return self._settings()["scope"]

    def _skill(self) -> str:
        return self._settings()["skill"]

    def _resolve_command(self, settings: dict[str, str]) -> list[str]:
        """``STRATA_MCP_COMMAND`` if set, else the ``strata-mcp`` of the engine PM selected."""
        explicit = _split_command(settings.get("command", ""))
        if explicit:
            return explicit
        found = engine.installed_engine()
        return [str(found)] if found else []

    def is_available(self) -> bool:
        """Config only, no network, no install: a scope is set and the engine is there or can be
        provisioned lazily."""
        if not self._scope():
            return False
        return _resolvable(self._resolve_command(self._settings())) or engine.lazy_install_allowed()

    def unavailable_reason(self) -> str:
        if not self._scope():
            return (
                "STRATA_AGENT_SCOPE is not set for this profile; set it (and STRATA_AGENT_SKILL) "
                "in the profile's env to bind it to a Strata scope."
            )
        explicit = self._settings()["command"].strip()
        if explicit:
            return f"the strata-mcp command {explicit!r} was not found; fix {COMMAND_ENV}."
        return f"the Strata engine ({engine.ENGINE_NAME}) is not installed; {engine.SETUP_HINT}."

    def identity_signature(self) -> dict[str, Any]:
        return {"strata": {"scope": self._scope(), "skill": self._skill()}}

    # -- lifecycle ----------------------

    def initialize(self, session_id: str, **kwargs: Any) -> None:
        self._session_id = session_id
        self._init_error = None
        home = kwargs.get("hermes_home")
        self._hermes_home = str(home) if home else self._hermes_home
        self._bound = self._resolve(self._hermes_home)  # bound once for this profile
        settings = self._bound
        if not settings["scope"]:
            self._init_error = StrataError(UNBOUND, self.unavailable_reason())
            return
        command = self._resolve_command(settings)
        if not command:
            try:  # the lazy path: PM refuses when security.allow_lazy_installs is off
                command = [str(engine.ensure_engine(settings["engine"], explicit=False))]
            except engine.EngineUnavailable as exc:
                self._init_error = StrataError(UNREACHABLE, f"{self.unavailable_reason()} ({exc})")
                return
        if not _resolvable(command):
            self._init_error = StrataError(UNREACHABLE, self.unavailable_reason())
            return
        env = self._engine_env(settings)
        client = StrataClient(command, env, cwd=settings["project"] or None)
        try:
            client.start()
        except StrataError as exc:
            self._init_error = exc
            return
        self._client = client
        self.queue_prefetch("", session_id=session_id)

    def _engine_env(self, settings: dict[str, str]) -> dict[str, str]:
        """The engine's whole environment, built from three sources and nothing else: the runtime
        allowlist (copied from the launch process), this profile's scoped settings, and, only if
        the profile chose it, the provider key it added with ``hermes model``."""
        env = {k: os.environ[k] for k in _RUNTIME_ENV_NAMES if k in os.environ}
        env[SCOPE_ENV] = settings["scope"]
        if settings["skill"]:
            env[SKILL_ENV] = settings["skill"]
        for engine_name, _plain, _strata in _JUDGE_PASSTHROUGH:
            if settings[engine_name]:
                env[engine_name] = settings[engine_name]
        if settings["judge_key"]:  # a Hermes-route key reaches only the engine subprocess
            env[ENGINE_JUDGE_ENV] = settings["judge_key"]
        shared = self._shared_key(settings)
        if shared is not None:
            key, base_url = shared
            env[ENGINE_JUDGE_ENV] = key
            env["JUDGE_BASE_URL"] = base_url
        self._warn_old_setup(settings)
        return env

    def _hermes_cmd(self) -> str:
        """``hermes`` for the default profile, ``hermes -p <name>`` for a named one."""
        if not self._hermes_home:
            return "hermes -p <profile>"
        home = Path(self._hermes_home)
        if home.parent.name == "profiles":
            return f"hermes -p {home.name}"
        return "hermes"

    def _shared_key(self, settings: dict[str, str]) -> tuple[str, str] | None:
        """STRATA_JUDGE_KEY_FROM: the profile's own ``hermes model`` key for the judge, with its
        address, or ``None`` (and one log line saying why). Log lines never carry a value."""
        choice = settings["key_from"]
        if choice in _NO_SHARING:
            return None  # blank, or the schema's own "project" / "key" choices
        if choice not in _SHARED_KEYS:
            logger.warning(
                "%s has a value that is not 'anthropic' or 'openrouter'; no key is shared.",
                KEY_FROM_ENV,
            )
            return None
        if settings["judge_key"]:
            logger.info(
                "%s is set, so %s is ignored and the explicit key is used.",
                JUDGE_KEY_ENV,
                KEY_FROM_ENV,
            )
            return None
        key_name, base_url = _SHARED_KEYS[choice]
        if choice == "anthropic" and not settings["JUDGE_MODEL"]:
            logger.warning(
                "Sharing the Anthropic key needs %s (an Anthropic model id) for this profile.",
                MODEL_ENV,
            )
            return None
        key = _read(key_name, self._hermes_home)
        if not key:
            if choice == "anthropic" and any(_read(n, self._hermes_home) for n in _LOGIN_NAMES):
                logger.warning(
                    "This profile signs in to Anthropic with a login, which Strata doesn't share "
                    "with the judge. Add an Anthropic API key with `%s model`, or set %s.",
                    self._hermes_cmd(),
                    JUDGE_KEY_ENV,
                )
            else:
                logger.warning(
                    "%s=%s, but this profile has no %s key. Add it with `%s model`, or set %s.",
                    KEY_FROM_ENV,
                    choice,
                    choice,
                    self._hermes_cmd(),
                    JUDGE_KEY_ENV,
                )
            return None
        return key, base_url

    def _warn_old_setup(self, settings: dict[str, str]) -> None:
        """1.23.0 passed ANTHROPIC_AUTH_TOKEN and ANTHROPIC_BASE_URL on from the launch
        environment; 1.23.1 does not. Say so once, without a value."""
        if not (os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_BASE_URL")):
            return
        if settings["judge_key"] or settings["key_from"] or settings["JUDGE_BASE_URL"]:
            return
        logger.warning(
            "Strata 1.23.1 no longer passes ANTHROPIC_AUTH_TOKEN/ANTHROPIC_BASE_URL to the judge. "
            "Run `%s memory setup strata` and choose a judge key.",
            self._hermes_cmd(),
        )

    def shutdown(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            client.close()

    # -- recall: always from the cache ----------------------

    def system_prompt_block(self) -> str:
        return tools.SYSTEM_BLOCK.format(scope=self._scope() or "(unbound)")

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        with self._lock:
            return self._cache

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        client = self._client
        with self._lock:
            if client is None:
                return
            if self._refreshing:
                self._again = True  # one more refresh follows the one in flight
                return
            self._refreshing = True
        spawn_context_thread(self._refresh, name="strata-prefetch", args=(client,)).start()

    def _refresh(self, client: StrataClient) -> None:
        try:
            data = client.call_tool(tools.READ_PERSPECTIVE, {})
            text = render_perspective(data)
            count = sum(
                len(layer.get("directives") or [])
                + len((layer.get("summary") or {}).get("directives") or [])
                for layer in data.get("layers", [])
            )
            with self._lock:
                self._cache, self._directives = text, count
        except StrataError as exc:
            logger.debug("strata prefetch failed: %s", exc.message)
        finally:
            with self._lock:
                again, self._again = self._again, False
                self._refreshing = again
            if again:
                spawn_context_thread(self._refresh, name="strata-prefetch", args=(client,)).start()

    def recall_status(self) -> RecallStatus | None:
        with self._lock:
            return RecallStatus("Strata", self._directives) if self._cache else None

    # -- tools ----------------------

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return [dict(schema) for schema in tools.SCHEMAS]

    def handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs: Any) -> str:
        """Run one tool; always return a JSON string, errors included (never raise into Hermes)."""
        try:
            if tool_name == tools.STATUS:
                return json.dumps(self._status())
            if tool_name == tools.READ_PERSPECTIVE:
                return json.dumps(self._require_client().call_tool(tool_name, {}))
            sent = tools.server_arguments(tool_name, args or {}, self._scope())
            return json.dumps(self._require_client().call_tool(tool_name, sent))
        except KeyError:
            return json.dumps(
                {"error": f"{self.name} has no tool {tool_name!r}.", "code": "unknown"}
            )
        except StrataError as exc:
            return json.dumps({"error": f"{exc.message} {_UNTOUCHED}", "code": exc.code})

    def _require_client(self) -> StrataClient:
        if self._client is None:
            raise self._init_error or StrataError(UNREACHABLE, "Strata is not running.")
        return self._client

    def _status(self) -> dict[str, Any]:
        up = self._client is not None and self._client.is_up()
        return {
            "scope": self._scope() or None,
            "skill": self._skill() or None,
            "server": "up" if up else "down",
            "problem": None if up or self._init_error is None else self._init_error.message,
        }

    # -- setup ----------------------

    def get_config_schema(self) -> list[dict[str, Any]]:
        return [
            {
                "key": "scope",
                "description": "The Strata scope this profile is bound to (STRATA_AGENT_SCOPE)",
                "required": True,
                "env_var": SCOPE_ENV,
            },
            {
                "key": "skill",
                "description": "The Strata skill this profile acts as (STRATA_AGENT_SKILL)",
                "required": False,
                "env_var": SKILL_ENV,
            },
            {
                "key": "project_dir",
                "description": (
                    "The registered Strata project (the folder holding .strata/config.toml) "
                    "the engine runs in"
                ),
                "required": False,
                "env_var": PROJECT_ENV,
            },
            {
                "key": "judge_key_from",
                "description": (
                    "Where the judge gets its key (STRATA_JUDGE_KEY_FROM): project (the Strata "
                    "project's own .env), key (a Strata judge key), or the key you already added "
                    "in Hermes with `hermes model` (anthropic or openrouter)"
                ),
                "required": False,
                "choices": ["project", "key", "anthropic", "openrouter"],
                "default": "project",
                "env_var": KEY_FROM_ENV,
            },
            {
                "key": "judge_model",
                "description": (
                    "The judge model (STRATA_JUDGE_MODEL); required with the Anthropic key, "
                    "optional with the OpenRouter key"
                ),
                "required": False,
                "env_var": MODEL_ENV,
            },
        ]

    def get_status_config(self, config: dict[str, Any] | None = None) -> dict[str, Any]:
        """What ``hermes memory status`` shows (Hermes passes the ``memory.strata`` block)."""
        settings = self._settings()
        return {
            "scope": settings["scope"] or None,
            "skill": settings["skill"] or None,
            "project_dir": settings["project"] or None,
            "engine": self._engine_line(settings),
        }

    def _engine_line(self, settings: dict[str, str]) -> str:
        explicit = _split_command(settings["command"])
        if explicit:
            return f"custom command {' '.join(explicit)}"
        found = engine.installed_engine()
        if found:
            return f"installed at {found}"
        if engine.lazy_install_allowed():
            return f"{settings['engine']} will be installed on the first chat"
        return f"not installed, and lazy installs are off; {engine.SETUP_HINT}"

    def post_setup(self, hermes_home: str, config: dict[str, Any]) -> None:
        """``hermes memory setup strata``: bootstrap the engine, check the settings, activate.

        Hermes 0.23.3 runs nothing else for the named form (``memory_setup.cmd_setup_provider``)
        and stops after this hook, so it does all three. It never prompts: the settings were
        collected by the install's ``requires_env`` prompts (or are set in the profile's ``.env``).
        """
        self._hermes_home = str(hermes_home)
        settings = self._resolve(self._hermes_home)
        try:
            path = engine.ensure_engine(settings["engine"], explicit=True)
            print(f"  Strata engine ready: {path}")
        except engine.EngineUnavailable as exc:
            print(f"  Strata engine not installed: {exc}\n  Retry: {engine.SETUP_HINT}.")
        missing = [
            env_name
            for env_name, key in ((SCOPE_ENV, "scope"), (PROJECT_ENV, "project"))
            if not settings[key]
        ]
        if missing:
            print(
                f"  Missing for this profile: {', '.join(missing)}. Set them in this profile's "
                "env file (hermes config set / the profile .env)."
            )
        self._choose_judge_key(settings)
        from hermes_cli.config import save_config  # noqa: PLC0415

        if not isinstance(config.get("memory"), dict):
            config["memory"] = {}
        config["memory"]["provider"] = self.name
        save_config(config)
        print("  Memory provider: strata (saved to config.yaml)")

    def _choose_judge_key(self, settings: dict[str, str]) -> None:
        """Ask once where the judge gets its key. Only here: Hermes never walks our config schema,
        because ``post_setup`` takes over. Only on a TTY, and only when neither a judge key nor the
        choice is set. The answer is written through Hermes's own env writer."""
        if settings["judge_key"] or settings["key_from"]:
            return
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(
                f"  Judge key: not chosen. To use the key you added with `hermes model`, run "
                f"`{self._hermes_cmd()} config set {KEY_FROM_ENV} openrouter` "
                "(or anthropic)."
            )
            return
        print(
            "  Where should the Strata judge get its key?\n"
            "    1) Keep the key in the Strata project's .env (the default)\n"
            "    2) Enter a Strata judge key\n"
            "    3) Use the Anthropic API key you added in Hermes (`hermes model`)\n"
            "    4) Use the OpenRouter API key you added in Hermes (`hermes model`)"
        )
        answer = input("  Choose 1-4 [1]: ").strip() or "1"
        writes: dict[str, str] = {}
        if answer == "2":
            key = getpass.getpass("  Strata judge key: ").strip()
            if key:
                writes[JUDGE_KEY_ENV] = key
        elif answer in ("3", "4"):
            writes[KEY_FROM_ENV] = "anthropic" if answer == "3" else "openrouter"
            if answer == "3" and not settings["JUDGE_MODEL"]:
                model = input("  Anthropic model id for the judge: ").strip()
                if model:
                    writes[MODEL_ENV] = model
        if writes:
            self._write_profile_env(writes)
            print("  Saved to this profile.")
        elif answer not in ("1", "2"):
            print(
                "  Not chosen; run memory setup again or use "
                f"`{self._hermes_cmd()} config set {KEY_FROM_ENV} openrouter`."
            )

    def _write_profile_env(self, values: dict[str, str]) -> None:
        """Hermes's own env writer (the one ``memory_setup._write_env_vars`` uses), under this
        profile's home. Never a ``.env`` file written by this plugin."""
        from hermes_cli.config import save_env_value  # noqa: PLC0415
        from hermes_constants import (  # noqa: PLC0415
            reset_hermes_home_override,
            set_hermes_home_override,
        )

        token = set_hermes_home_override(self._hermes_home) if self._hermes_home else None
        try:
            for name, value in values.items():
                try:
                    save_env_value(name, value)
                except ValueError as exc:
                    print(f"  Skipping {name}: {exc}")
        finally:
            if token is not None:
                reset_hermes_home_override(token)

    def save_config(self, values: dict[str, Any], hermes_home: str) -> None:
        """The wizard has written the env fields; this is the explicit engine bootstrap.

        Where lazy installs are off this is the step that installs the engine. It never raises
        into the wizard: a failure is printed with what to do next.
        """
        try:
            path = engine.ensure_engine(self._settings()["engine"], explicit=True)
        except engine.EngineUnavailable as exc:
            print(f"  Strata engine not installed: {exc}\n  Retry: {engine.SETUP_HINT}.")
            return
        print(f"  Strata engine ready: {path}")
