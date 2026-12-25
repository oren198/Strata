"""S13 (#300): the operator reads and edits a skill. Every save is backed up and recorded."""

from __future__ import annotations

import os
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import skill_edit as se
from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.record_store import RecordStore
from strata.settings import get_settings
from tests.test_126_s8_actions import _env
from tests.test_console_graph_shell import _node
from tests.v121_126_support import World

OLD = "---\nname: reviewer\ndescription: >-\n  Reviews a change\n  before merge.\ntools: [Read]\n---\n# Reviewer\n\nRead the diff.\n"  # noqa: E501
URL = "http://127.0.0.1:8000"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    _file(w, "reviewer").parent.mkdir(parents=True)
    _file(w, "reviewer").write_text(OLD, encoding="utf-8")
    yield w
    w.close()
    get_settings.cache_clear()


def _file(w: World, name: str) -> Path:
    return w.tmp_path / ".claude" / "skills" / name / "SKILL.md"


def _edits(w: World) -> list[dict[str, Any]]:
    return w.store.list_skill_edits()


def _save(w: World, name: str = "reviewer", **more: Any) -> dict[str, Any]:  # noqa: ANN401
    more.setdefault("reason", "Clearer.")
    more.setdefault("is_new", not _file(w, name).is_file())
    if "base_hash" not in more:
        path = _file(w, name)
        more["base_hash"] = se.text_hash(path.read_bytes()) if path.is_file() else ""
    return se.save(w.fleet, w.store, name, **more)


def test_the_form_changes_the_two_parts_and_keeps_the_rest_byte_for_byte(world: World) -> None:
    shown = se.read_skill(world.fleet, "reviewer")
    assert shown["description"] == "Reviews a change before merge."
    assert shown["body"] == "# Reviewer\n\nRead the diff.\n" and shown["header"] == "ok"

    _save(world, description="Reviews: all of it.", body="Read everything.\n")

    assert _file(world, "reviewer").read_text("utf-8") == (
        "---\nname: reviewer\ndescription: 'Reviews: all of it.'\ntools: [Read]\n---\n"
        "Read everything.\n"
    )


def test_a_save_backs_up_the_old_text_and_is_recorded(world: World) -> None:
    result = _save(world, text="Do less.\n")

    assert result["recorded"] is True
    backup = world.tmp_path / result["backup"]
    assert backup.read_text("utf-8") == OLD
    assert backup.parts[-4:-1] == ("backups", "skills", "reviewer")
    (edit,) = _edits(world)
    assert (edit["skill"], edit["action"], edit["reason"]) == ("reviewer", "edit", "Clearer.")
    assert edit["backup_path"] == result["backup"]


def test_a_new_skill_is_written_with_its_header(world: World) -> None:
    result = _save(world, "deploy", description="Ships it.", body="Ship.\n")

    assert _file(world, "deploy").read_text("utf-8") == (
        "---\nname: deploy\ndescription: Ships it.\n---\nShip.\n"
    )
    assert result["backup"] is None and _edits(world)[0]["action"] == "create"


def test_a_file_changed_since_the_preview_is_refused_and_left_alone(world: World) -> None:
    stale = se.preview(world.fleet, world.store, "reviewer", is_new=False, text="Mine.\n")[
        "base_hash"
    ]
    _file(world, "reviewer").write_text("Theirs.\n", encoding="utf-8")

    with pytest.raises(se.SkillRefused) as refused:
        _save(world, text="Mine.\n", base_hash=stale)

    assert refused.value.kind == "stale"
    assert _file(world, "reviewer").read_text("utf-8") == "Theirs.\n" and _edits(world) == []


def test_no_backup_no_save(world: World) -> None:
    blocked = world.tmp_path / ".strata" / "backups"
    blocked.parent.mkdir(exist_ok=True)
    blocked.write_text("a file, so no folder can be made", encoding="utf-8")

    with pytest.raises(se.SkillRefused, match="backed up"):
        _save(world, text="Do less.\n")

    assert _file(world, "reviewer").read_text("utf-8") == OLD


def test_a_saved_file_whose_record_fails_is_answered_as_saved(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*_: Any, **__: Any) -> None:  # noqa: ANN401
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(RecordStore, "append_skill_edit", fail)

    result = _save(world, text="Do less.\n")

    assert result["recorded"] is False and _file(world, "reviewer").read_text() == "Do less.\n"
    assert len([r for r in caplog.records if "not recorded" in r.getMessage()]) == 1


@pytest.mark.parametrize(
    ("name", "more", "said"),
    [
        ("../escape", {"text": "x"}, "name"),
        ("Bad Name", {"text": "x"}, "name"),
        ("reviewer", {"text": "x" * (200 * 1024 + 1)}, "200 KB"),
        ("reviewer", {"text": "---\nname: [\n---\nx"}, "header"),
        ("reviewer", {"text": "Fine.", "reason": "  "}, "reason"),
        ("notes", {"text": "x"}, "without a SKILL.md"),
    ],
)
def test_what_cannot_be_saved_is_refused_in_words(
    world: World, name: str, more: dict[str, Any], said: str
) -> None:
    (world.tmp_path / ".claude" / "skills" / "notes").mkdir()

    with pytest.raises(se.SkillRefused, match=said):
        _save(world, name, **more)

    assert _file(world, "reviewer").read_text("utf-8") == OLD and _edits(world) == []


def test_a_link_out_of_the_skills_folder_is_never_written(world: World) -> None:
    outside = world.tmp_path / "outside.md"
    outside.write_text("Keep me.", encoding="utf-8")
    _file(world, "linked").parent.mkdir()
    os.symlink(outside, _file(world, "linked"))

    assert se.read_skill(world.fleet, "linked")["editable"] is False
    with pytest.raises(se.SkillRefused):
        _save(world, "linked", text="Changed.")

    assert outside.read_text("utf-8") == "Keep me."


def test_a_file_that_is_not_text_cannot_be_edited(world: World) -> None:
    _file(world, "reviewer").write_bytes(b"\xff\xfe\x00")

    shown = se.read_skill(world.fleet, "reviewer")

    assert shown["editable"] is False and "text" in shown["why"]


def test_a_broken_header_is_shown_as_the_raw_file(world: World) -> None:
    _file(world, "reviewer").write_text("---\nname: [\n---\nBody\n", encoding="utf-8")

    shown = se.read_skill(world.fleet, "reviewer")

    assert shown["header"] == "broken" and shown["text"].startswith("---") and shown["editable"]


def test_the_preview_writes_nothing_and_says_who_gets_the_text(world: World) -> None:
    world.fleet.mutate(
        lambda raw: {
            **raw,
            "scopes": [
                {**s, "permitted_skills": ["reviewer"]} if s["id"] == "g_web" else s
                for s in raw["scopes"]
            ],
        }
    )

    seen = se.preview(
        world.fleet, world.store, "reviewer", is_new=False, description="New.", body="B\n"
    )
    new = se.preview(world.fleet, world.store, "deploy", is_new=True, description="D.", body="B\n")

    assert (
        _file(world, "reviewer").read_text("utf-8") == OLD and not _file(world, "deploy").exists()
    )
    assert seen["who"] == {"named": ["Web"], "any_skill": ["Org", "Api"]}
    assert ["description: New.", True] in seen["after"] and ["Read the diff.", True] in seen[
        "before"
    ]
    assert new["is_new"] and any("can use this one right away" in n for n in new["notes"])


def test_a_shipped_skill_says_so(world: World) -> None:
    _file(world, "strata-worker").parent.mkdir()
    _file(world, "strata-worker").write_text("x\n", encoding="utf-8")

    notes = se.preview(world.fleet, world.store, "strata-worker", is_new=False, text="y\n")["notes"]

    assert any("strata register --diff" in n for n in notes)


def test_applied_changes_names_the_edit_and_the_routes_answer(world: World) -> None:
    body = {"name": "reviewer", "is_new": False, "text": "Do less.\n"}
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        shown = http.get("/skills/reviewer").json()
        seen = http.post("/skills/diff", json=body).json()
        saved = http.post(
            "/skills/save", json={**body, "reason": "Short.", "base_hash": seen["base_hash"]}
        )
        again = http.post(
            "/skills/save", json={**body, "reason": "Short.", "base_hash": seen["base_hash"]}
        )
        acts = http.get("/fleet/acts").json()["acts"]
        missing = http.get("/skills/nothing")

    assert shown["editable"] and saved.json()["recorded"] is True
    assert (again.status_code, missing.status_code) == (409, 404)
    assert acts[-1]["summary"] == "Operator edited skill reviewer: Short."


@pytest.mark.parametrize("url", ["/skills/diff", "/skills/save"])
def test_the_write_routes_are_the_operators_and_behind_the_checks(world: World, url: str) -> None:
    body = {"name": "reviewer", "is_new": False, "text": "x", "reason": "r", "base_hash": ""}
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        foreign = http.post(url, json=body, headers={"Origin": "http://evil.example"})
        scoped = http.post(url, json={**body, "bound_scope": "g_web"})
    with TestClient(protect_console(create_app(), token="a-token"), base_url=URL) as http:
        bare = http.post(url, json=body)

    assert (foreign.status_code, scoped.status_code, bare.status_code) == (403, 400, 401)
    assert _file(world, "reviewer").read_text("utf-8") == OLD


def test_the_commands_show_and_edit_through_the_same_door(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "new.md"
    source.write_text("Do less.\n", encoding="utf-8")

    assert main(["skills", "show", "reviewer"]) == 0
    assert "Read the diff." in capsys.readouterr().out
    args = ["skills", "edit", "reviewer", "--from-file", str(source), "--reason", "Short."]
    assert main(args) == 0
    out = capsys.readouterr().out

    assert "backups" in out and _file(world, "reviewer").read_text() == "Do less.\n"
    assert _edits(world)[0]["reason"] == "Short."
    assert main(["skills", "edit", "Bad Name", "--from-file", str(source), "--reason", "r"]) == 1
    assert "name" in capsys.readouterr().err


HOSTILE = '<img src=x onerror="alert(1)">\n**bold**\n'


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_previews_the_engines_answer_as_plain_text_and_saves(world: World) -> None:
    _file(world, "reviewer").write_text(f"---\ndescription: d\n---\n{HOSTILE}", encoding="utf-8")
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answers = {
            path: http.get(path).json()
            for path in (
                "/scopes",
                "/skills",
                "/skills/reviewer",
                "/fleet",
                "/fleet/acts",
                "/attention",
            )  # fmt: skip
        }
        answers["/skills/diff"] = http.post(
            "/skills/diff",
            json={"name": "reviewer", "is_new": False, "description": "d", "body": "Plain.\n"},
        ).json()
    out = _node(
        """
        const posted = [];
        const answer = async (path, options) => {
          if (path === "/skills/save") {
            posted.push(JSON.parse(options.body));
            return { status: 200, body: { saved: true, recorded: true, backup: "b" } };
          }
          if (path === "/skills/diff") posted.push(JSON.parse(options.body));
          return answers[path] ? { status: 200, body: answers[path] } : { status: 404, body: {} };
        };
        const page = require(DOM).open(UI, { answer });
        const link = () => page.all(".shell-nav button").find((b) => b.textContent === "Fleet");
        await page.until(() => link(), "the link");
        await page.click(link());
        await page.until(() => page.all('[data-edit="reviewer"]').length === 1, "the row");
        await page.click(page.one('[data-edit="reviewer"]'));
        await page.until(() => page.all("dialog textarea").length === 1, "the editor");
        await page.set(page.one("dialog textarea"), "Plain.\\n");
        await page.fire(page.one("dialog form"), "submit");
        await page.until(() => page.all("[data-diff]").length === 1, "the preview");
        const seen = page.text("[data-diff]"), images = page.all("img").length;
        await page.set(page.one('dialog input[data-reason]'), "Plainer.");
        await page.fire(page.one("dialog form"), "submit");
        await page.until(() => page.all("dialog").length === 0, "the dialog closing");
        return { seen, images, saved: posted[posted.length - 1] };
        """,
        answers=answers,
    )

    assert '<img src=x onerror="alert(1)">' in out["seen"] and "**bold**" in out["seen"]
    assert out["images"] == 0
    assert out["saved"] == {
        "name": "reviewer", "is_new": False, "description": "d", "body": "Plain.\n",
        "reason": "Plainer.",
        "base_hash": answers["/skills/diff"]["base_hash"],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("name", "is_new", "said"),
    [
        ("reviewer", True, "There is already a skill named reviewer. Edit it instead."),
        ("deploy", False, "There is no skill named deploy. Add it with New skill."),
    ],
)
def test_a_new_skill_never_replaces_one_and_an_edit_never_makes_one(
    world: World, name: str, is_new: bool, said: str
) -> None:
    for refuse in (
        lambda: se.preview(world.fleet, world.store, name, is_new=is_new, text="x\n"),
        lambda: _save(world, name, is_new=is_new, text="x\n"),
    ):
        with pytest.raises(se.SkillRefused, match=said):
            refuse()

    assert (
        _file(world, "reviewer").read_text("utf-8") == OLD and not _file(world, "deploy").exists()
    )


def test_the_command_makes_a_new_skill_only_with_new(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "new.md"
    source.write_text("Ship.\n", encoding="utf-8")
    edit = ["skills", "edit", "--from-file", str(source), "--reason", "r"]

    assert main([*edit, "deploy"]) == 1
    assert "There is no skill named deploy. Add it with --new." in capsys.readouterr().err
    assert main([*edit, "reviewer", "--new"]) == 1
    assert "already a skill named reviewer" in capsys.readouterr().err
    assert main([*edit, "deploy", "--new"]) == 0
    assert _file(world, "deploy").read_text("utf-8") == "Ship.\n"


def test_saving_with_no_change_is_refused_in_words(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    said = "Nothing has changed, so nothing is saved."
    with pytest.raises(se.SkillRefused, match=said):
        se.preview(world.fleet, world.store, "reviewer", is_new=False, text=OLD)
    with pytest.raises(se.SkillRefused, match=said):
        _save(world, text=OLD)
    source = tmp_path / "same.md"
    source.write_text(OLD, encoding="utf-8")
    args = ["skills", "edit", "reviewer", "--from-file", str(source), "--reason", "r"]

    assert main(args) == 1 and said in capsys.readouterr().err
    assert _edits(world) == []


def test_the_preview_marks_three_lines_around_each_change(world: World) -> None:
    old = "".join(f"line {i}\n" for i in range(45))
    _file(world, "reviewer").write_text(old, encoding="utf-8")

    seen = se.preview(
        world.fleet, world.store, "reviewer", is_new=False,
        text=old.replace("line 20\n", "line twenty\n").replace("line 40\n", "line 40\nadded\n"),
    )  # fmt: skip

    assert seen["near"]["before"] == [*range(17, 24), *range(38, 44)]
    assert seen["near"]["after"] == [*range(17, 24), *range(38, 45)]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_shortens_the_preview_and_asks_before_losing_changes(world: World) -> None:
    old = "".join(f"line {i}\n" for i in range(45))
    _file(world, "reviewer").write_text(old, encoding="utf-8")
    new = old.replace("line 20\n", "line twenty\n")
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answers = {
            path: http.get(path).json()
            for path in (
                "/scopes",
                "/skills",
                "/skills/reviewer",
                "/fleet",
                "/fleet/acts",
                "/attention",
            )  # fmt: skip
        }
        answers["/skills/diff"] = http.post(
            "/skills/diff",
            json={"name": "reviewer", "is_new": False, "description": "", "body": new},
        ).json()
    out = _node(
        """
        const answer = async (path) =>
          answers[path] ? { status: 200, body: answers[path] } : { status: 404, body: {} };
        const page = require(DOM).open(UI, { answer });
        const questions = [];
        let yes = false;
        globalThis.confirm = window.confirm = (q) => { questions.push(q); return yes; };
        const link = () => page.all(".shell-nav button").find((b) => b.textContent === "Fleet");
        await page.until(() => link(), "the link");
        await page.click(link());
        const open = async () => {
          await page.until(() => page.all('[data-edit="reviewer"]').length === 1, "the row");
          await page.click(page.one('[data-edit="reviewer"]'));
          await page.until(() => page.all("dialog textarea").length === 1, "the editor");
        };
        const gone = () => page.all("dialog").length === 0;
        await open();
        await page.click(page.button("Cancel"));
        await page.until(gone, "an unchanged editor closing");
        const unasked = questions.length;
        await open();
        await page.set(page.one("dialog textarea"), "Changed.\\n");
        await page.click(page.button("Cancel"));
        const stayed = !gone();
        await page.fire(page.one("dialog"), "cancel");  // Escape
        const stayedAgain = !gone();
        await page.fire(page.one("dialog form"), "submit");
        await page.until(() => page.all("[data-diff]").length === 1, "the preview");
        const short = page.text("[data-diff]");
        await page.click(page.button("Show the whole file"));
        const whole = page.text("[data-diff]");
        yes = true;
        await page.click(page.button("Cancel"));
        await page.until(gone, "the editor closing");
        return { unasked, stayed, stayedAgain, short, whole, questions };
        """,
        answers=answers,
    )

    assert out["unasked"] == 0 and out["stayed"] and out["stayedAgain"]
    assert out["questions"] == ["Discard your changes?"] * 3
    assert "line 17" in out["short"] and "line twenty" in out["short"]
    assert "line 10" not in out["short"] and "unchanged" in out["short"]
    assert "line 10" in out["whole"]
