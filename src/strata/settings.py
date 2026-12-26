"""Central env-var-driven settings for the Strata backend.

All settings are prefixed ``STRATA_`` in the environment.  The ``db_path``
and ``summaries_dir`` values may also be set via ``.env`` files.

The ``anthropic_api_key`` field accepts either ``STRATA_ANTHROPIC_API_KEY``
or the bare ``ANTHROPIC_API_KEY`` (the convention used by the Anthropic SDK
and most tooling) — from process env *or* a ``.env`` file. The prefixed name
wins when both are set.

The fleet config path is read from ``STRATA_FLEET_CONFIG`` (an explicit
alias, not the auto-generated ``STRATA_FLEET_YAML_PATH``) so that the CLI,
the README, and the backend all resolve the same single canonical file.

Usage::

    from strata.settings import get_settings

    settings = get_settings()  # cached singleton
"""

from __future__ import annotations

import contextlib
import functools
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from strata import file_settings, memory_settings
from strata.judge_usage import parse_daily_token_cap
from strata.session_state import DEFAULT_SESSION_IDLE_WINDOW_SECONDS

DEFAULT_MIGRATION_LOCK_TIMEOUT_S = 30.0

#: The default judge (measured 2026-09-20; see the README's "Choosing a judge").
DEFAULT_JUDGE_MODEL = "qwen/qwen3-235b-a22b-2507"
DEFAULT_JUDGE_BASE_URL = "https://openrouter.ai/api"
#: What an install that only ever had an Anthropic key keeps judging with.
KEPT_JUDGE_MODEL = "claude-haiku-4-5"

#: Env-var names consulted for the judge API key (single source of truth for
#: settings resolution and preflight / doctor messages).
JUDGE_API_KEY_ENV = "JUDGE_API_KEY"
STRATA_JUDGE_API_KEY_ENV = "STRATA_JUDGE_API_KEY"
ANTHROPIC_API_KEY_ENV = "ANTHROPIC_API_KEY"
STRATA_ANTHROPIC_API_KEY_ENV = "STRATA_ANTHROPIC_API_KEY"

#: Why the judge resolved the way it did (:attr:`ResolvedJudge.reason`).
JUDGE_REASON_DEFAULT = "default"
JUDGE_REASON_KEPT = "kept_anthropic"
JUDGE_REASON_OVERRIDE = "override"
#: An Anthropic key (``sk-ant-``) with the judge pointed at OpenRouter: the key is never sent.
JUDGE_REASON_REFUSED = "refused_key"

#: What a user sees when :data:`JUDGE_REASON_REFUSED` applies. Never carries any part of the key.
REFUSED_KEY_MESSAGE = (
    "JUDGE_BASE_URL points at OpenRouter, but the key is an Anthropic key (sk-ant-...). Strata did "
    "not send it. Set JUDGE_API_KEY to an OpenRouter key, or unset JUDGE_BASE_URL."
)

_ANTHROPIC_KEY_PREFIX = "sk-ant-"


def _looks_anthropic(key: str | None) -> bool:
    """Whether *key* is an ``sk-ant-`` key, for the comparison only: leading spaces and quotes are
    ignored here (they are often pasted along), and the key that is SENT is never altered."""
    return bool(key) and key.lstrip(" \t\r\n\"'").startswith(_ANTHROPIC_KEY_PREFIX)


def _is_openrouter_host(host: str) -> bool:
    """Whether *host* is ``openrouter.ai`` or a subdomain of it (a parsed host, not a substring)."""
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def judge_provider_label(base_url: str | None) -> str:
    """Human-readable provider name derived from a judge endpoint URL."""
    host = _base_url_host(base_url)
    if host is None or host == "api.anthropic.com":
        return "Anthropic"
    if _is_openrouter_host(host):
        return "OpenRouter"
    return host


def _base_url_host(base_url: str | None) -> str | None:
    """The lowercased host of *base_url* (port and path ignored); a bare ``host/path`` works too."""
    if not base_url:
        return None
    from urllib.parse import urlsplit  # noqa: PLC0415

    text = base_url.strip()
    try:
        host = urlsplit(text if "://" in text else f"//{text}").hostname
    except ValueError:
        return None
    # a trailing dot names the same host ("openrouter.ai.")
    return host.lower().rstrip(".") if host else None


@dataclass(frozen=True)
class ResolvedJudge:
    """The judge Strata will actually use, and why. ``base_url`` None = api.anthropic.com."""

    model: str
    base_url: str | None
    api_key: str | None
    reason: str
    #: #224: the configured provider pin (``JUDGE_PROVIDER``/
    #: ``STRATA_JUDGE_PROVIDER``), carried through unresolved — whether it
    #: actually applies depends on the endpoint (OpenRouter only), which
    #: this dataclass does not itself decide; see
    #: ``scope_manager._is_openrouter_client`` and ``__main__._judge_line``.
    provider: str | None = None


def resolve_judge(
    *,
    model: str | None,
    base_url: str | None,
    judge_api_key: str | None,
    anthropic_api_key: str | None,
    judge_provider: str | None = None,
) -> ResolvedJudge:
    """The single place that decides which judge model and endpoint are used.

    Inputs are the *explicit* settings only (None = not set): ``model`` is
    ``JUDGE_MODEL`` / ``STRATA_MANAGER_MODEL``; ``base_url`` is
    ``JUDGE_BASE_URL``; the two keys are ``JUDGE_API_KEY`` and the old
    ``ANTHROPIC_API_KEY`` / ``STRATA_ANTHROPIC_API_KEY``; ``judge_provider``
    is ``JUDGE_PROVIDER`` / ``STRATA_JUDGE_PROVIDER`` (#224) — carried
    straight through onto the result, never itself part of the
    model/endpoint decision below.

    The rule (no silent switch — an upgrade must never change a judge, or post a
    user's Anthropic key to a third-party router):

    * an explicit model / base URL always wins;
    * an Anthropic key with no explicit ``JUDGE_BASE_URL`` stays on the Anthropic
      endpoint (model = the explicit one, else ``claude-haiku-4-5``). Two cases count
      as an Anthropic key, each for a reason:

      - **An ``sk-ant-`` ``JUDGE_API_KEY`` is an Anthropic key.** ``strata register``
        wrote ``JUDGE_API_KEY=<key>`` before the default changed, so an existing
        install's Anthropic key lives under that name; without this it would be sent to
        OpenRouter on upgrade.
      - **An explicit model with only an Anthropic key keeps the Anthropic endpoint.**
        ``JUDGE_MODEL`` / ``STRATA_MANAGER_MODEL`` alone chose a model, not a provider;
        moving the endpoint too would send the Anthropic key to a router.

    * otherwise the default judge: ``qwen/qwen3-235b-a22b-2507`` on
      ``https://openrouter.ai/api``, each half replaced by its explicit setting.
    """
    key = judge_api_key or anthropic_api_key
    key_is_anthropic = bool(key) and (not judge_api_key or _looks_anthropic(judge_api_key))
    if not base_url and key_is_anthropic:
        model = model or KEPT_JUDGE_MODEL
        reason = JUDGE_REASON_KEPT if model == KEPT_JUDGE_MODEL else JUDGE_REASON_OVERRIDE
        return ResolvedJudge(model, None, key, reason, judge_provider)
    model = model or DEFAULT_JUDGE_MODEL
    base_url = base_url or DEFAULT_JUDGE_BASE_URL
    # Explicit lines that just restate the default (what `strata register` writes beside
    # a captured key) are still the default judge — "configured" only when they differ.
    is_default = model == DEFAULT_JUDGE_MODEL and base_url == DEFAULT_JUDGE_BASE_URL
    host = _base_url_host(base_url)
    if _looks_anthropic(key) and host and _is_openrouter_host(host):
        # An Anthropic key is never sent to OpenRouter. The result carries NO key, so every
        # caller treats it as "no key" (reads work, contributions wait unjudged).
        return ResolvedJudge(model, base_url, None, JUDGE_REASON_REFUSED, judge_provider)
    return ResolvedJudge(
        model,
        base_url,
        key,
        JUDGE_REASON_DEFAULT if is_default else JUDGE_REASON_OVERRIDE,
        judge_provider,
    )


#: The Settings fields a running process re-reads when the project file changes.
_REREAD = frozenset(k.name for k in file_settings.FILE_KEYS if k.field and not k.restart)


def _config_for(env_file: object) -> Path | None:
    """The project file of the project whose ``.env`` is *env_file* (the working directory's)."""
    start = Path(env_file).parent if isinstance(env_file, str | Path) else None
    return memory_settings.project_config_path(start)


class _ProjectFileSource(PydanticBaseSettingsSource):
    """The restart-only keys of ``.strata/config.toml`` (1.26), above the environment. The other
    file keys are not here: :meth:`Settings.__getattribute__` reads them on each access."""

    def __init__(
        self,
        settings_cls: type[BaseSettings],
        given: Mapping[str, Any],
        dotenv: PydanticBaseSettingsSource,
    ) -> None:
        super().__init__(settings_cls)
        self.given = set(given)
        self.env_file = getattr(dotenv, "env_file", None)

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:  # noqa: ANN401
        return None, field_name, False  # unused: __call__ builds the whole mapping

    def __call__(self) -> dict[str, Any]:
        path = _config_for(self.env_file)
        file_settings.keys_in_file(path)
        values: dict[str, Any] = {}
        for name in ("manager_model", "judge_provider", "judge_base_url"):
            spec = file_settings.BY_NAME[name]
            # an explicit constructor argument, under either name, still wins
            if self.given & {name, *spec.env}:
                continue
            if name == "judge_base_url":
                value = file_settings.base_url_from_file(
                    path, os.environ, file_settings.read_dotenv(self.env_file)
                )
            else:
                value = file_settings.file_value(spec, path)[1]
            if value is not None:
                values[spec.env[0]] = value
        return values


def resolve_judge_from_env(env: Mapping[str, str]) -> ResolvedJudge:
    """:func:`resolve_judge` over a raw env mapping (callers with no :class:`Settings`)."""
    return resolve_judge(
        model=env.get("STRATA_MANAGER_MODEL") or env.get("JUDGE_MODEL") or None,
        base_url=env.get("STRATA_JUDGE_BASE_URL") or env.get("JUDGE_BASE_URL") or None,
        judge_api_key=env.get(STRATA_JUDGE_API_KEY_ENV) or env.get(JUDGE_API_KEY_ENV) or None,
        anthropic_api_key=env.get(STRATA_ANTHROPIC_API_KEY_ENV)
        or env.get(ANTHROPIC_API_KEY_ENV)
        or None,
        judge_provider=env.get("STRATA_JUDGE_PROVIDER") or env.get("JUDGE_PROVIDER") or None,
    )


class Settings(BaseSettings):
    """Application-wide configuration driven by environment variables.

    All fields use the ``STRATA_`` prefix (set via ``model_config``).
    """

    model_config = SettingsConfigDict(
        env_prefix="STRATA_",
        env_file=".env",
        extra="ignore",
        # Allow fields with an explicit validation_alias (fleet_yaml_path ←
        # STRATA_FLEET_CONFIG) to still be set by their Python name in code
        # and tests, not only via the env alias.
        populate_by_name=True,
    )

    db_path: str = Field(default="./strata.db")
    summaries_dir: str = Field(default="./summaries")
    fleet_yaml_path: str = Field(
        default="./fleet.yaml",
        validation_alias="STRATA_FLEET_CONFIG",
    )
    # Reachable as JUDGE_MODEL (provider-generic name) or the original
    # STRATA_MANAGER_MODEL — both are listed explicitly because setting a
    # validation_alias suppresses pydantic-settings' auto-generated
    # STRATA_-prefixed mapping. STRATA_MANAGER_MODEL wins when both are set.
    manager_model: str = Field(
        default=DEFAULT_JUDGE_MODEL,
        validation_alias=AliasChoices("STRATA_MANAGER_MODEL", "JUDGE_MODEL"),
    )
    # #224: an OpenRouter provider name to pin every judge call to (e.g.
    # "Alibaba"), or unset for today's behaviour (unpinned). Same dual-alias
    # shape as manager_model above, for the same reason (an explicit
    # validation_alias suppresses the auto-generated STRATA_-prefixed one).
    # Ignored entirely on a non-OpenRouter judge endpoint — see
    # scope_manager._is_openrouter_client.
    judge_provider: str | None = Field(
        default=None,
        validation_alias=AliasChoices("STRATA_JUDGE_PROVIDER", "JUDGE_PROVIDER"),
    )
    summary_max_words: int = Field(default=500, ge=1)
    # ADR 0013 D3: the word budget for a scope's PUBLISHED FACE (its own
    # published items, summed the same way summary_max_words is — see
    # scope_manager._content_word_count). Publication now travels exactly
    # one edge, so a face is bounded against its readers, never multiplied
    # by chain depth. Defaults to summary_max_words' default: a publication
    # is a SELECTION from the summary it is distilled from, so it cannot
    # coherently be given more room than the summary itself. Enforced by the
    # scope-manager at judgment time (mirrors summary_max_words' own
    # enforcement point) — never retroactively against items already
    # published.
    publication_max_words: int = Field(default=500, ge=1)
    # ADR 0011 D2: how many of the newest contributions in the scope-manager's
    # recency window keep their full verbatim text. Everything older renders as
    # a mechanical digest row. Raise it when phrasing-level duplicate detection
    # needs more than the digest carries.
    window_verbatim_tail: int = Field(default=3, ge=0)
    # ADR 0011 D2: how many of the newest contributions the recency window
    # spans — the windowed record read the judgment and refresh paths hand the
    # scope-manager. Raise it when judgment needs deeper record history in
    # view; lower it to shrink the prompt.
    recency_window_size: int = Field(default=20, ge=1)
    # Issue #130: how many contributions one page of a record read carries.
    # The record is append-only and only ever grows, so an unbounded read is
    # unbounded by construction; a page bounds the response without hiding
    # anything — the rest is one cursor away. Raise it to walk a long record in
    # fewer round trips; lower it to fit a tighter response budget.
    record_page_size: int = Field(default=20, ge=1)
    # #210: how many words of memory (summary context plus directive text) a scope with no
    # description needs before `strata doctor` and the Console suggest a description drawn
    # from it. A suggestion threshold only: a scope's own memory is never used as an implied
    # purpose to decline. Mirrors scope_manager.IMPLIED_PURPOSE_MIN_WORDS.
    implied_purpose_min_words: int = Field(default=50, ge=1)
    # M3: how long (seconds) a session with no recorded end may sit idle before
    # the write-back rate counts it as ended (a killed server never stamps its
    # own end). `strata stats writeback --idle-window` overrides it per run.
    session_idle_window_seconds: int = Field(default=DEFAULT_SESSION_IDLE_WINDOW_SECONDS, ge=1)
    # ADR 0011 D3: how many queued contributions one judgment call may carry.
    # A cap keeps the prompt bounded and keeps a failed call from stranding
    # more than a cap's worth of contributions at once. The default of 1 judges
    # every contribution on its own; raising it opts into coalescing.
    judgment_batch_cap: int = Field(default=1, ge=1)
    # 1.25.1: how long (seconds) opening the store waits for another process that holds it,
    # usually one upgrading it, before it gives up with MigrationLockTimeout.
    migration_lock_timeout_s: float = Field(default=DEFAULT_MIGRATION_LOCK_TIMEOUT_S)
    # #246: unset means no daily cap. A non-integer or a negative value is
    # off, not zero — zero would refuse every judge call.
    judge_daily_token_cap: int | None = Field(default=None)

    @field_validator("migration_lock_timeout_s", mode="before")
    @classmethod
    def _usable_lock_timeout(cls, value: object) -> float:
        """A positive number of seconds; anything else is the default, so no typo stops a start."""
        try:
            seconds = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return DEFAULT_MIGRATION_LOCK_TIMEOUT_S
        if not (math.isfinite(seconds) and seconds > 0):
            return DEFAULT_MIGRATION_LOCK_TIMEOUT_S
        return min(seconds, 86400.0)  # SQLite takes the wait as a 32-bit count of milliseconds

    @field_validator("judge_daily_token_cap", mode="before")
    @classmethod
    def _cap_off_when_unset(cls, value: object) -> int | None:
        return parse_daily_token_cap(value)

    # An explicit validation_alias (rather than the auto-generated
    # STRATA_ANTHROPIC_API_KEY-only mapping) so the bare ANTHROPIC_API_KEY
    # spelling — the convention used by the Anthropic SDK and most tooling —
    # is honored from *both* process env and the .env file, not just process
    # env. Order matters: STRATA_ANTHROPIC_API_KEY is tried first, so it
    # wins when both are set. Before this, a bare `ANTHROPIC_API_KEY=...`
    # line in .env was silently ignored — pydantic-settings only mapped the
    # prefixed name from the env file, and the runtime fallback below only
    # ever read live process env, never .env.
    anthropic_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(STRATA_ANTHROPIC_API_KEY_ENV, ANTHROPIC_API_KEY_ENV),
    )
    # Provider-generic judge configuration. JUDGE_API_KEY / JUDGE_BASE_URL
    # let the judge point at any endpoint that speaks the Anthropic Messages
    # API (a router, a proxy, a self-hosted gateway) — not only the direct
    # Anthropic API. JUDGE_API_KEY wins over anthropic_api_key when both are
    # set; see build_judge_client() below for the precedence.
    judge_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(STRATA_JUDGE_API_KEY_ENV, JUDGE_API_KEY_ENV),
    )
    # Defaults to OpenRouter; resolve_judge() keeps an Anthropic-key-only install on
    # the Anthropic endpoint (None) — see there. Read the *resolved* value here.
    judge_base_url: str | None = Field(
        default=DEFAULT_JUDGE_BASE_URL,
        validation_alias=AliasChoices("STRATA_JUDGE_BASE_URL", "JUDGE_BASE_URL"),
    )

    _resolved_judge: ResolvedJudge | None = PrivateAttr(default=None)
    _given: frozenset[str] = PrivateAttr(default=frozenset())
    _config_path: Path | None = PrivateAttr(default=None)

    def __init__(self, **data: Any) -> None:  # noqa: ANN401
        super().__init__(**data)
        self._given = frozenset(data)
        self._config_path = _config_for(data.get("_env_file", self.model_config.get("env_file")))

    def __getattribute__(self, name: str) -> Any:  # noqa: ANN401
        if name in _REREAD:
            private = object.__getattribute__(self, "__pydantic_private__")
            if private and private.get("_config_path") and name not in private["_given"]:
                present, value = file_settings.file_value(
                    file_settings.BY_NAME[name], private["_config_path"]
                )
                if present:
                    return value
        return super().__getattribute__(name)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        project = _ProjectFileSource(settings_cls, init_settings(), dotenv_settings)
        return init_settings, project, env_settings, dotenv_settings, file_secret_settings

    @model_validator(mode="after")
    def _fallback_api_key(self) -> Settings:
        """Last-resort fallback: read bare ``ANTHROPIC_API_KEY``/``JUDGE_API_KEY``
        from process env.

        The ``validation_alias`` above already covers both spellings from
        both env-var and .env sources; this only matters if some other
        settings-construction path (e.g. explicit kwargs) bypassed that.
        """
        if self.anthropic_api_key is None:
            self.anthropic_api_key = os.environ.get(ANTHROPIC_API_KEY_ENV)
        if self.judge_api_key is None:
            self.judge_api_key = os.environ.get(JUDGE_API_KEY_ENV)
        # Resolve the judge from what was *explicitly* set, then write the result back
        # so every reader of manager_model / judge_base_url sees the resolved judge.
        given = self.model_fields_set
        resolved = resolve_judge(
            model=self.manager_model if "manager_model" in given else None,
            base_url=self.judge_base_url if "judge_base_url" in given else None,
            judge_api_key=self.judge_api_key,
            anthropic_api_key=self.anthropic_api_key,
            judge_provider=self.judge_provider,
        )
        self.manager_model = resolved.model
        self.judge_base_url = resolved.base_url
        self._resolved_judge = resolved
        return self

    @property
    def effective_judge_key(self) -> str | None:
        """The key a judge client may carry: ``JUDGE_API_KEY`` else the Anthropic key, and None when
        :func:`resolve_judge` refused it (an Anthropic key for an OpenRouter endpoint)."""
        if self.resolved_judge.reason == JUDGE_REASON_REFUSED:
            return None
        return self.judge_api_key or self.anthropic_api_key

    @property
    def resolved_judge(self) -> ResolvedJudge:
        """The judge in effect, and why (:func:`resolve_judge`)."""
        assert self._resolved_judge is not None
        return self._resolved_judge

    def build_judge_client(self):  # -> anthropic.Anthropic
        """Construct the judge's Anthropic-Messages-API client.

        ``JUDGE_API_KEY`` wins when set; otherwise ``anthropic_api_key``
        (the old ``ANTHROPIC_API_KEY`` / ``STRATA_ANTHROPIC_API_KEY`` names)
        is used as a working, deprecated fallback. Delegates the actual
        construction to :func:`construct_judge_client` — see that function's
        docstring for why it, not this method, is the single construction
        site.
        """
        client = construct_judge_client(
            api_key=self.effective_judge_key, base_url=self.judge_base_url
        )
        if self.resolved_judge.reason == JUDGE_REASON_REFUSED:
            _set_attr(client, "_strata_key_refused", True)  # the judge's own error names the cause
        return client


def construct_judge_client(
    *,
    api_key: str | None,
    base_url: str | None = None,
    max_retries: int | None = None,
    timeout: float | None = None,
):  # -> anthropic.Anthropic
    """Construct the judge's Anthropic-Messages-API client from a resolved
    ``(api_key, base_url)`` pair.

    The single place every ``anthropic.Anthropic(...)`` construction in the
    codebase should go through — both :meth:`Settings.build_judge_client`
    (which resolves credentials from a constructed ``Settings``) and callers
    that resolve credentials their own way (e.g. the freshness evaluator,
    which reads a raw subprocess env dict via
    :func:`resolve_judge_credentials`) route through this one function, so
    the kwarg-assembly logic — ``base_url`` passed only when configured —
    lives in exactly one place. The endpoint must speak the Anthropic
    Messages API — a router/proxy/self-hosted gateway that does so works via
    JUDGE_BASE_URL.
    """
    import anthropic  # noqa: PLC0415

    host = _base_url_host(base_url)
    to_openrouter = bool(host) and _is_openrouter_host(host)
    kwargs: dict = {}
    if base_url:
        kwargs["base_url"] = base_url
    if max_retries is not None:
        kwargs["max_retries"] = max_retries
    if timeout is not None:
        kwargs["timeout"] = timeout
    # Toward OpenRouter only: the SDK reads ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN from the
    # environment whenever a credential is None, and would send them to OpenRouter. So it is never
    # handed None there: a placeholder goes in, then the credentials are set explicitly. Every
    # other endpoint is constructed exactly as before: the key is passed through unchanged.
    if to_openrouter and api_key is None:
        client = anthropic.Anthropic(api_key="placeholder", **kwargs)
        _set_attr(client, "api_key", None)
        _set_attr(client, "auth_token", None)
        return client
    client = anthropic.Anthropic(api_key=api_key, **kwargs)
    token = getattr(client, "auth_token", None) or ""
    if to_openrouter and _looks_anthropic(token):
        _set_attr(client, "auth_token", None)
    return client


def _set_attr(client: object, name: str, value: object) -> None:
    """Set a client attribute; a stand-in client (tests, a patched SDK) may not take one."""
    with contextlib.suppress(AttributeError, TypeError):
        setattr(client, name, value)


def judge_no_key_message(client: object) -> str | None:
    """The cause to show when *client* carries no key because the pairing refused it, else None."""
    return REFUSED_KEY_MESSAGE if getattr(client, "_strata_key_refused", False) is True else None


def _is_openrouter_client(client: object) -> bool:
    """#224: True only when *client*'s ``base_url`` host is ``openrouter.ai``.

    A bare Anthropic endpoint, a local/bridge judge, or any other router
    must never receive a provider pin — request-level OpenRouter provider
    preference (``extra_body.provider``) is an OpenRouter-specific
    extension and would be meaningless (at best ignored, at worst
    rejected) elsewhere. Mirrors
    ``strata_evals.judge_trace._is_openrouter_client`` exactly — evals
    cannot be imported from here (the dependency only ever runs the other
    direction), so this small, stable check is duplicated rather than
    shared.
    """
    base_url = getattr(client, "base_url", None)
    host = getattr(base_url, "host", None) if base_url is not None else None
    return host == "openrouter.ai"


def apply_provider_pin(
    kwargs: dict[str, Any], *, provider: str | None, client: object
) -> dict[str, Any]:
    """#224: the ONE place an OpenRouter provider pin is decided and merged.

    Mutates and returns *kwargs* in place. Every LLM call site in the
    engine that can run against a configured ``JUDGE_PROVIDER`` —
    :meth:`~strata.scope_manager.ScopeManager._messages_create`, the
    freshness evaluator's drafter (``freshness._default_draft_fn``), and
    ``strata doctor``'s live probe (``__main__._probe_judge_live``) — calls
    this instead of merging ``extra_body`` itself, so there is exactly one
    place deciding whether a pin applies.

    A no-op when *provider* is ``None`` (unset — today's behaviour,
    *kwargs* reach the real call completely unchanged) or *client* is not
    OpenRouter-shaped (:func:`_is_openrouter_client`) — any other endpoint
    ignores the setting entirely. Any other ``extra_body`` key already in
    *kwargs* is preserved untouched; only ``"provider"`` is written.
    """
    if provider is not None and _is_openrouter_client(client):
        extra_body = dict(kwargs.get("extra_body") or {})
        extra_body["provider"] = {"order": [provider], "allow_fallbacks": False}
        kwargs["extra_body"] = extra_body
    return kwargs


def resolve_judge_credentials(env: dict[str, str]) -> tuple[str | None, str | None]:
    """Resolve ``(api_key, base_url)`` for the judge from a raw env mapping.

    For callers that hold a raw ``env`` dict rather than a constructed
    :class:`Settings` — e.g. the freshness evaluator, which runs as a
    detached subprocess and reads its own env snapshot rather than
    ``get_settings()``. Same precedence as :meth:`Settings.build_judge_client`:
    ``JUDGE_API_KEY`` (either spelling) wins; the deprecated
    ``ANTHROPIC_API_KEY`` / ``STRATA_ANTHROPIC_API_KEY`` names are a working
    fallback.
    """
    resolved = resolve_judge_from_env(env)
    return resolved.api_key, resolved.base_url


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings singleton.

    The ``lru_cache`` means the :class:`Settings` object is constructed once
    per process.  Tests may clear the cache via
    ``get_settings.cache_clear()`` and then override
    ``app.dependency_overrides[get_settings]`` to inject alternative values.
    """
    return Settings()
