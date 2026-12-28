"""1.27 (#334, part a): small faults found while releasing and using 1.26.0."""

from __future__ import annotations

from pathlib import Path

import pytest

import strata
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

# ---------------------------------------------------------------------------
# The MCP server's version
# ---------------------------------------------------------------------------


async def test_the_initialize_answer_names_stratas_version(tmp_path: Path) -> None:
    import anyio
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    (tmp_path / "summaries").mkdir()
    mod = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path))
    )
    server = mod.mcp._mcp_server
    async with (
        create_client_server_memory_streams() as (client, served),
        anyio.create_task_group() as tasks,
    ):
        tasks.start_soon(server.run, *served, server.create_initialization_options())
        async with ClientSession(*client) as session:
            answer = await session.initialize()
        tasks.cancel_scope.cancel()

    assert answer.serverInfo.name == "strata"
    assert answer.serverInfo.version == strata.__version__


# ---------------------------------------------------------------------------
# A scope with no skill on a scope that needs one
# ---------------------------------------------------------------------------


def _skill_fleet(tmp_path: Path) -> Path:
    path = tmp_path / "fleet.yaml"
    path.write_text(
        "strata:\n  - {id: L0, name: team, ordinal: 0}\n"
        "scopes:\n"
        "  - {id: g_dev, name: Dev, stratum_id: L0, permitted_skills: [builder, reviewer]}\n"
        "  - {id: g_ops, name: Ops, stratum_id: L0}\n"
        "edges: []\n",
        encoding="utf-8",
    )
    return path


def _started_without_skill(tmp_path: Path):
    """The server module as main() leaves it for g_dev with no STRATA_AGENT_SKILL."""
    (tmp_path / "summaries").mkdir()
    mod = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_skill_fleet(tmp_path))
    )
    fleet = mod._load_fleet()
    (mod._AGENT_SCOPE, mod._AGENT_SKILL, config, binding) = mod._validate_binding(
        fleet, "g_dev", None, project_config_found=True
    )
    mod._STARTUP_ERRORS_CONFIG, mod._STARTUP_ERRORS_BINDING = config, binding
    mod._UNRESOLVED = True
    return mod, fleet


def test_the_not_bound_message_names_the_missing_skill_and_the_permitted_ones(
    tmp_path: Path,
) -> None:
    mod, fleet = _started_without_skill(tmp_path)

    message = mod._unresolved_message(fleet)

    first_paragraph = message.split("\n\n")[0]
    assert "which skill" in first_paragraph
    assert "'g_dev'" in first_paragraph
    assert "builder, reviewer" in first_paragraph
    assert "which scope should this session act as?" not in first_paragraph
    [failure] = mod._STARTUP_ERRORS_BINDING
    assert failure.startswith("STRATA_AGENT_SKILL is not set")
    assert "'g_dev'" in failure
    assert "builder, reviewer" in failure
    assert "strata_bind(scope_id='g_dev', skill=" in failure


async def test_the_question_to_the_user_names_the_skills_and_takes_one(tmp_path: Path) -> None:
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import ElicitResult

    mod, _ = _started_without_skill(tmp_path)
    asked = []

    async def answer(context, params):
        asked.append(params)
        return ElicitResult(action="accept", content={"scope_id": "g_dev", "skill": "reviewer"})

    async with create_connected_server_and_client_session(
        mod.mcp, elicitation_callback=answer
    ) as session:
        result = await session.call_tool("strata_read_perspective", {})

    [params] = asked
    assert "'g_dev'" in params.message
    assert "builder, reviewer" in params.message
    assert "skill" in params.requestedSchema["properties"]
    assert not result.isError, result.content
    assert (mod._AGENT_SCOPE, mod._AGENT_SKILL) == ("g_dev", "reviewer")


# ---------------------------------------------------------------------------
# `strata --help`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["freshness-hook"],
        ["freshness-evaluator", "--session-id", "s", "--transcript-path", "t"],
        ["session-start-hook"],
    ],
)
def test_help_hides_an_internal_command_that_still_parses(
    argv: list[str], capsys: pytest.CaptureFixture
) -> None:
    from strata.__main__ import _build_parser

    parser = _build_parser()
    printed = parser.format_help()

    assert "==SUPPRESS==" not in printed
    assert argv[0] not in printed
    assert callable(parser.parse_args(argv).func)


# ---------------------------------------------------------------------------
# Doctor: accepted notes and no summary file
# ---------------------------------------------------------------------------


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Path:
    """A registered project with a migrated database, in a temporary folder."""
    import argparse

    from strata.__main__ import cmd_register
    from strata.migrator import run_migrations

    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    args = argparse.Namespace(path=str(tmp_path), diff=False, bootstrap_venv=False)
    assert cmd_register(args) == 0
    run_migrations(str(tmp_path / ".strata" / "strata.db"))
    capsys.readouterr()
    return tmp_path


def _add_judged_note(project: Path, decision: str) -> None:
    from strata.record_store import ContributorRef, RecordStore

    with RecordStore(str(project / ".strata" / "strata.db")) as store:
        note = store.append_contribution(
            scope_id="g_root",
            content="We bake at five.",
            proposed_classification="context",
            subject="baking",
            supersedes=None,
            contributor=ContributorRef(
                scope_id="g_root", skill="strata-worker", session_id="s1", ts="2026-12-01T08:00:00Z"
            ),
        )
        store.record_judgment(
            contribution_id=note.id, decision=decision, judged_by="scope-manager", notes=""
        )


def _doctor(capsys: pytest.CaptureFixture) -> str:
    import argparse

    from strata.__main__ import cmd_doctor

    cmd_doctor(argparse.Namespace())
    captured = capsys.readouterr()
    return captured.out + captured.err


def test_doctor_warns_of_accepted_notes_with_no_summary_file(
    project: Path, capsys: pytest.CaptureFixture
) -> None:
    _add_judged_note(project, "accept_as_context")

    output = _doctor(capsys)

    [line] = [one for one in output.splitlines() if "Summaries:" in one]
    assert "no summary file" in line
    assert "g_root" in line


@pytest.mark.parametrize("decision", ["decline", None])
def test_doctor_says_nothing_of_summaries_when_nothing_was_accepted(
    decision: str | None, project: Path, capsys: pytest.CaptureFixture
) -> None:
    if decision:
        _add_judged_note(project, decision)

    assert "Summaries:" not in _doctor(capsys)


def test_doctor_says_nothing_of_summaries_when_the_file_is_there(
    project: Path, capsys: pytest.CaptureFixture
) -> None:
    from strata.summary_store import ScopeSummary, SummaryStore

    _add_judged_note(project, "accept_as_context")
    SummaryStore(str(project / ".strata" / "summaries")).write(
        "g_root",
        ScopeSummary(
            scope_id="g_root",
            directives=[],
            context="We bake at five.",
            updated_at="2026-12-01T08:00:00Z",
        ),
    )

    assert "Summaries:" not in _doctor(capsys)


# ---------------------------------------------------------------------------
# `strata left-memory` on a replaced directive
# ---------------------------------------------------------------------------


def test_left_memory_says_what_replaced_a_directive(tmp_path: Path) -> None:
    from strata.left_memory import format_left_memory, left_memory
    from strata.record_store import RecordStore
    from strata.summary_store import SummaryStore
    from tests import v126_s9_support as bakery

    bakery.build(tmp_path)
    with RecordStore(str(tmp_path / "strata.db")) as store:
        printed = format_left_memory(
            left_memory(
                fleet=bakery.fleet_of(tmp_path),
                record_store=store,
                summary_store=SummaryStore(str(tmp_path / "summaries")),
            )
        )

    lines = printed.splitlines()
    assert "2026-10-02 08:00:05  Counter  directive c_rye1  Replaced by c_rye2" in lines
    assert "2026-11-02 08:00:05  Counter  directive c_rye2  Replaced by c_rye3" in lines
    assert "by supersede" not in printed
    # what left otherwise is told as before
    assert "directive c_till  left memory, by retire: The new till counts itself." in printed


# ---------------------------------------------------------------------------
# The CI round trip waits for the server to stop
# ---------------------------------------------------------------------------


def _roundtrip_script():
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "scripts" / "ci_mcp_roundtrip.py"
    spec = importlib.util.spec_from_file_location("ci_mcp_roundtrip_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Clock:
    """``time``, as far as the wait uses it: ``sleep`` moves ``monotonic`` on."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_the_round_trip_waits_for_a_server_that_stops_late(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = _roundtrip_script()
    clock = _Clock()
    monkeypatch.setattr(script, "_pid_alive", lambda pid: pid == 7 and clock.now < 3)

    assert script._still_running({7, 8}, clock=clock) == []
    assert 3 <= clock.now < 4


def test_the_round_trip_gives_up_on_a_server_after_ten_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = _roundtrip_script()
    clock = _Clock()
    monkeypatch.setattr(script, "_pid_alive", lambda pid: True)

    assert script._still_running({9, 7}, clock=clock) == [7, 9]
    assert 10 <= clock.now < 11


# ---------------------------------------------------------------------------
# What the user answers to the question
# ---------------------------------------------------------------------------


async def _answer_the_question(mod, content: dict):
    """Read the perspective and answer the question with *content*: ``(result, asked)``."""
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import ElicitResult

    asked = []

    async def answer(context, params):
        asked.append(params)
        return ElicitResult(action="accept", content=content)

    async with create_connected_server_and_client_session(
        mod.mcp, elicitation_callback=answer
    ) as session:
        result = await session.call_tool("strata_read_perspective", {})
    return result, asked


@pytest.mark.parametrize(
    ("content", "why"),
    [
        ({"scope_id": "g_dev", "skill": "cook"}, "skill 'cook' is not in the permitted skills"),
        ({"scope_id": "g_dev", "skill": "  "}, "no skill was given"),
        ({"scope_id": "g_dev"}, "no skill was given"),
    ],
)
async def test_a_refused_answer_says_why(content: dict, why: str, tmp_path: Path) -> None:
    mod, _ = _started_without_skill(tmp_path)

    result, asked = await _answer_the_question(mod, content)

    assert len(asked) == 1
    assert result.isError
    [said] = [block.text for block in result.content]
    assert "was refused, so nothing was bound" in said
    assert why in said
    assert "builder, reviewer" in said
    assert said.index("STOP") < said.index("was refused")
    assert mod._UNRESOLVED


async def test_a_scope_that_waives_skills_takes_the_one_typed(tmp_path: Path) -> None:
    mod, _ = _started_without_skill(tmp_path)

    result, _ = await _answer_the_question(mod, {"scope_id": "g_ops", "skill": "cook"})

    assert not result.isError, result.content
    assert (mod._AGENT_SCOPE, mod._AGENT_SKILL) == ("g_ops", "cook")


async def test_the_question_lists_each_scopes_own_skills(tmp_path: Path) -> None:
    mod, _ = _started_without_skill(tmp_path)
    (tmp_path / "fleet.yaml").write_text(
        (tmp_path / "fleet.yaml")
        .read_text(encoding="utf-8")
        .replace(
            "edges: []",
            "  - {id: g_qa, name: QA, stratum_id: L0, permitted_skills: [tester, lead],"
            " default_skill: tester}\nedges: []",
        ),
        encoding="utf-8",
    )

    _, [params] = await _answer_the_question(mod, {"scope_id": "g_ops"})

    lines = params.message.splitlines()
    assert "- g_dev: Dev (needs a skill: builder, reviewer)" in lines
    assert "- g_ops: Ops" in lines
    assert "- g_qa: QA (skills: tester, lead; default tester)" in lines
    field = params.requestedSchema["properties"]["skill"]
    assert field["title"] == "A permitted skill of the scope you pick"
    assert field["description"] == "Leave blank unless asked for one"


@pytest.mark.parametrize(
    ("supersedes", "told"),
    [("c_wrap1", "Replaced by c_wrap2"), (None, "left memory, by supersede")],
)
def test_left_memory_never_says_a_directive_replaced_itself(
    supersedes: str | None, told: str, tmp_path: Path
) -> None:
    """A row from before 1.25 (no ``directive_drops``), and the same row where the only note
    that names it is itself."""
    from strata.left_memory import format_left_memory, left_memory
    from strata.record_store import RecordStore
    from strata.summary_store import SummaryStore
    from tests import v126_s9_support as bakery

    bakery.build(tmp_path)
    with RecordStore(str(tmp_path / "strata.db")) as store:
        if supersedes is None:
            store._conn.execute("UPDATE contributions SET supersedes = NULL WHERE id = 'c_wrap2'")
            store._conn.execute("UPDATE contributions SET supersedes = id WHERE id = 'c_wrap1'")
            store._conn.commit()
        printed = format_left_memory(
            left_memory(
                fleet=bakery.fleet_of(tmp_path),
                record_store=store,
                summary_store=SummaryStore(str(tmp_path / "summaries")),
            )
        )

    assert f"directive c_wrap1  {told}" in printed
    assert "Replaced by c_wrap1" not in printed


def test_doctor_says_nothing_of_the_summaries_of_an_archived_scope(
    project: Path, capsys: pytest.CaptureFixture
) -> None:
    fleet = project / ".strata" / "fleet.yaml"
    text = fleet.read_text(encoding="utf-8")
    assert "id: g_root" in text
    _add_judged_note(project, "accept_as_context")
    fleet.write_text(text.replace("id: g_root", "id: g_root\n    status: archived"), "utf-8")

    assert "Summaries:" not in _doctor(capsys)


def test_doctor_says_when_it_could_not_check_the_summaries(
    project: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata.record_store import RecordStore

    def broken(self, *, scope_id: str):
        raise OSError("disk")

    monkeypatch.setattr(RecordStore, "list_contribution_states", broken)

    [line] = [one for one in _doctor(capsys).splitlines() if "Summaries:" in one]
    assert "could not check (OSError)" in line
