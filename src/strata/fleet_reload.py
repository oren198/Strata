"""Lazy fleet reload — stat-before-read freshness for ``fleet.yaml``.

ADR 0002 loaded ``fleet.yaml`` once, at process startup, and served every
fleet-reading request from that in-memory mirror for the life of the
process. That is fine until something else — an agent, an operator, another
process — edits ``fleet.yaml`` out of band: the running Console backend or
MCP server keeps answering from the stale snapshot until it is restarted
(the incident this module fixes — see the dated addendum in
``docs/adr/0002-fleet-config-source-of-truth.md``).

:class:`FleetReloader` is the ONE place that decides "is fleet.yaml still
what I last loaded?" — both :mod:`strata.app` (the FastAPI backend, via
``app.state.fleet_reloader``) and :mod:`strata.mcp.server` (the MCP server,
via its module-level singleton) wrap their :class:`~strata.fleet_config.FleetConfig`
in one of these rather than reimplementing the check twice.

Strategy: stat the file (mtime + size) before serving any fleet-reading call.
Unchanged → return the cached :class:`FleetConfig` with no re-parse. Changed →
reload through :meth:`FleetConfig.load`, so the full set of load-time
invariants runs again. A reload that fails validation (or fails to parse at
all) does NOT propagate to the caller once a good fleet has been served
before: the reloader keeps serving the last good :class:`FleetConfig` and
records a plain-language warning on :attr:`FleetReloader.warning`, so a typo
mid-edit degrades to "stale but working" rather than "every fleet-reading
call now throws." The first load (no prior good config) still raises —
there is nothing valid to fall back to.

No watcher, no polling thread: the check is a single ``stat()`` call, paid
once per read, deliberately cheap enough that ADR 0004's "re-read on every
call" MCP design and a request-scoped FastAPI read both afford it.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from strata.fleet_config import FleetConfig

logger = logging.getLogger(__name__)

#: Empty fleet used when fleet.yaml does not exist yet (fresh install, or a
#: test harness that never wrote one). Matches the fallback both call sites
#: used before this module existed.
_EMPTY_FLEET = FleetConfig(strata=[], scopes=[], edges=[])


@dataclass(frozen=True)
class FleetFileFault:
    """Why the fleet file is not in effect, for ``strata attention`` (1.26, #289)."""

    text: str
    path: Path
    since: datetime


def load_error_text(exc: BaseException) -> str:
    """Why the fleet file did not load, naming only the check and the position: never text from the
    file. A YAML error's message quotes the offending line, and a fleet check's message names the
    item, either of which can hold a value the operator would not want shown or served (#289)."""
    if isinstance(exc, yaml.MarkedYAMLError):
        mark = exc.problem_mark or exc.context_mark
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark is not None else ""
        return f"not valid YAML{where}"
    kind = getattr(exc, "kind", None)
    return f"a fleet check failed [{kind}]" if isinstance(kind, str) else exc.__class__.__name__


def edited_at(path: Path) -> datetime:
    """When the file at *path* was last written."""
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)


class FleetReloader:
    """Serves a :class:`FleetConfig`, reloading from *path* only when it changed.

    Thread-safe (a single lock around the stat-check-reload sequence) so the
    FastAPI backend, which may serve requests from a thread pool, can share
    one reloader across requests without a torn read.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()  # get_with_fault holds it around get_with_warning
        self._config: FleetConfig | None = None
        self._stat_key: tuple[int, int] | None = None
        self._warning: str | None = None
        self._fault_since = datetime.now(tz=UTC)
        # True once a stat() has succeeded — distinguishes "this file has
        # never existed" (never sets a warning; an empty fleet is a normal
        # fresh-install shape) from "this file existed and then vanished"
        # (a reload-time failure, same as a corrupt edit — sets a warning).
        self._ever_existed = False
        # True only for the "existed, then vanished" case above — distinct
        # from "existed, then failed to parse" (both set .warning, but only
        # a vanished SOURCE FILE is a config-class problem the MCP server
        # gates memory tools on; see strata.mcp.server._require_bound_or_elicit).
        # Cleared the moment a reload succeeds again.
        self._source_missing = False

    @property
    def path(self) -> Path:
        """The ``fleet.yaml`` path this reloader watches."""
        return self._path

    @property
    def source_missing(self) -> bool:
        """Whether ``fleet.yaml`` existed and was successfully loaded at
        least once, but is now gone from disk — as opposed to merely
        having changed to something invalid (a typo mid-edit), or never
        having existed at all (a fresh install with no fleet.yaml yet).

        A vanished source file means the server may not even be reading
        the fleet its operator intends anymore; a changed-but-invalid file
        is a normal, correctable mid-edit stumble. Callers that need to
        gate on the former without gating on the latter (see
        ``strata.mcp.server._require_bound_or_elicit``) read this rather
        than pattern-matching :attr:`warning`'s text.
        """
        return self._source_missing

    @property
    def warning(self) -> str | None:
        """Plain-language warning from the most recent reload attempt, or ``None``.

        Set when a reload was attempted (the file's mtime/size changed) but
        the new content failed to load — invalid YAML, a fleet.yaml
        invariant violation, or the file being deleted after a good load.
        Cleared the next time a reload succeeds.
        """
        return self._warning

    def get(self) -> FleetConfig:
        """Return the current :class:`FleetConfig`, reloading if *path* changed.

        Convenience wrapper around :meth:`get_with_warning` for callers that
        only need the fleet. Prefer :meth:`get_with_warning` when you also
        need to know whether the last reload attempt failed — calling
        :meth:`get` and then reading :attr:`warning` in two steps is not
        atomic under concurrent access (another call could reload in
        between); :meth:`get_with_warning` returns both under one lock
        acquisition.
        """
        fleet, _ = self.get_with_warning()
        return fleet

    def get_with_fault(self) -> tuple[FleetConfig, FleetFileFault | None]:
        """:meth:`get_with_warning`, with the warning's file and time beside its text."""
        with self._lock:
            fleet, warning = self.get_with_warning()
            if warning is None:
                return fleet, None
            return fleet, FleetFileFault(warning, self._path, self._fault_since)

    def get_with_warning(self) -> tuple[FleetConfig, str | None]:
        """Return ``(fleet, warning)`` atomically, reloading if *path* changed.

        - File unchanged since the last read (same mtime + size) → returns
          the cached config, no re-parse.
        - File changed and loads cleanly → returns the freshly loaded
          config; the warning is cleared.
        - File changed but fails to load (invalid content, or the file was
          deleted), AND a good config was already cached → returns the STALE
          cached config with a warning describing the failure.
        - File changed but fails to load, and nothing has ever loaded
          successfully → raises (nothing valid to fall back to).
        - File has never existed → returns an empty :class:`FleetConfig` with
          no warning (a fresh install with no fleet.yaml yet is a normal
          shape, not a failure).
        """
        with self._lock:
            try:
                st = self._path.stat()
            except OSError:
                if self._config is not None:
                    if self._ever_existed:
                        # The file existed and is now gone — a reload-time
                        # failure like any other, not a silent fallback.
                        self._warning = (
                            f"fleet.yaml is missing (expected at {self._path}); "
                            "serving the last known-good fleet."
                        )
                        if not self._source_missing:
                            self._fault_since = datetime.now(tz=UTC)
                        self._source_missing = True
                        # the same file put back is read again, which clears the warning
                        self._stat_key = None
                        logger.warning("fleet.yaml missing, serving stale fleet: %s", self._path)
                    return self._config, self._warning
                # Never existed — an empty fleet is the normal shape here,
                # not a failure worth warning about.
                self._config = _EMPTY_FLEET
                self._stat_key = None
                return self._config, self._warning

            self._ever_existed = True
            stat_key = (st.st_mtime_ns, st.st_size)
            if self._config is not None and stat_key == self._stat_key:
                return self._config, self._warning

            try:
                loaded = FleetConfig.load(self._path)
            except Exception as exc:  # noqa: BLE001 - any load failure keeps serving stale
                self._stat_key = stat_key
                message = (
                    f"fleet.yaml changed but failed to reload: {load_error_text(exc)}. "
                    f"Serving the last known-good fleet; `strata bootstrap --config {self._path}` "
                    "shows the details."
                )
                if self._config is not None:
                    self._warning = message
                    self._fault_since = datetime.fromtimestamp(st.st_mtime, tz=UTC)
                    logger.warning("fleet reload failed, serving stale fleet: %s", exc)
                    return self._config, self._warning
                # Nothing to fall back to — the caller (startup path) needs
                # the real exception, not a swallowed one.
                logger.warning("fleet reload failed, no prior fleet to fall back to: %s", exc)
                raise
            else:
                self._config = loaded
                self._stat_key = stat_key
                self._warning = None
                self._source_missing = False
                return self._config, self._warning


__all__ = ["FleetFileFault", "FleetReloader", "edited_at", "load_error_text"]
