"""F2 (#285 box 3): the CLI reference, MCP tools and Settings pages are generated from the code.

Covers the Done-when rows of the F2 task:
1. the build writes all three pages, and running it twice gives identical bytes;
2. docs_checks fails when a command, tool or setting in the code is missing from its page,
   shown by adding a fake one to a temporary copy of the tree;
3. old versioned docs pages are unchanged;
4. nothing is copied by hand: the written pages match the generator's output;
5. (run separately) the full suite, ruff and the docs checks.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"

pytestmark = pytest.mark.skipif(
    not (WEBSITE / "docs_build.py").exists(),
    reason="website/ is not shipped in the sdist",
)


def _load(name: str):
    if str(WEBSITE) not in sys.path:
        sys.path.insert(0, str(WEBSITE))
    return importlib.import_module(name)


@pytest.fixture(scope="module")
def build():
    return _load("docs_build")


@pytest.fixture(scope="module")
def gen():
    return _load("docs_generate")


def _written(dest: Path, names) -> dict[str, bytes]:
    return {name: (dest / name).read_bytes() for name in names}


# --- row 1: the build writes all three pages; twice gives identical bytes -----------------------


def test_the_build_writes_the_three_generated_pages(build, gen, tmp_path: Path) -> None:
    pages = build.generate(tmp_path / "site")
    for name in gen.GENERATED_PAGES:
        assert name in pages, f"the build did not write {name}"
        assert (tmp_path / "site" / name).is_file(), f"{name} was not written to disk"
    assert pages[gen.CLI_PAGE].startswith("# CLI reference\n")
    assert pages[gen.MCP_PAGE].startswith("# MCP tools\n")
    assert pages[gen.SETTINGS_PAGE].startswith("# Settings\n")


def test_running_the_build_twice_gives_identical_bytes(build, gen, tmp_path: Path) -> None:
    build.generate(tmp_path / "first")
    build.generate(tmp_path / "second")
    first = _written(tmp_path / "first", gen.GENERATED_PAGES)
    second = _written(tmp_path / "second", gen.GENERATED_PAGES)
    assert first == second
    # Separate processes too: nothing may depend on hash order or on the clock.
    runs = []
    for run in ("1", "2"):
        dest = tmp_path / f"proc-{run}"
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); import docs_build; "
                "from pathlib import Path; docs_build.generate(Path(sys.argv[2]))",
                str(WEBSITE),
                str(dest),
            ],
            check=True,
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONHASHSEED": run},
        )
        runs.append(_written(dest, gen.GENERATED_PAGES))
    assert runs[0] == runs[1] == first


def test_generated_pages_carry_no_regex_replacement_artifacts(build, gen, tmp_path: Path) -> None:
    pages = build.generate(tmp_path / "site")
    for name in gen.GENERATED_PAGES:
        assert "\\1" not in pages[name], f"{name} shows a literal backslash-1"


def test_the_generated_pages_are_linked_from_the_home_page_and_llms_txt(
    build, gen, tmp_path: Path
) -> None:
    pages = build.generate(tmp_path / "site")
    _, descriptions = build.make_pages()
    llms = build.llms_txt(pages, descriptions, "https://example.test")
    for name in gen.GENERATED_PAGES:
        stem = name.removesuffix(".md")
        assert stem in pages["index.md"], f"the home page does not link {name}"
        assert f"/{name}" in llms, f"llms.txt does not list {name}"


# --- row 2: docs_checks fails when the code has something its page lacks -------------------------

_COPY_IGNORE = shutil.ignore_patterns(
    ".git", "_build", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv", ".strata"
)


def _temporary_copy(tmp_path: Path) -> Path:
    copy = tmp_path / "tree"
    shutil.copytree(ROOT, copy, ignore=_COPY_IGNORE, symlinks=True)
    return copy


def _run(copy: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=copy,
        env={**os.environ, "PYTHONPATH": str(copy / "src")},
        capture_output=True,
        text=True,
        check=False,
    )


def _generate_pages(copy: Path) -> Path:
    done = _run(copy, "website/docs_build.py", "--generate-only")
    assert done.returncode == 0, done.stdout + done.stderr
    return copy / "website" / "_build" / "src"


def _check_pages(copy: Path, pages: Path) -> subprocess.CompletedProcess[str]:
    return _run(copy, "website/docs_checks.py", "--no-build", "--pages-dir", str(pages))


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{path.name}: anchor {old!r} found {text.count(old)} times"
    path.write_text(text.replace(old, new), encoding="utf-8")


def _add_fake_command(copy: Path) -> None:
    _edit(
        copy / "src" / "strata" / "__main__.py",
        '    p_session_start_hook = sub.add_parser("session-start-hook")\n',
        '    p_session_start_hook = sub.add_parser("session-start-hook")\n'
        '    sub.add_parser("f2-fake-command", help="a fake command added by a test")\n',
    )


def _add_fake_tool(copy: Path) -> None:
    server = copy / "src" / "strata" / "mcp" / "server.py"
    with server.open("a", encoding="utf-8") as fh:
        fh.write(
            "\n\n@mcp.tool()\n"
            "def strata_f2_fake_tool() -> dict:\n"
            '    """A fake tool added by a test."""\n'
            "    return {}\n"
        )


def _add_fake_setting(copy: Path) -> None:
    settings = copy / "src" / "strata" / "memory_settings.py"
    with settings.open("a", encoding="utf-8") as fh:
        fh.write(
            "\n\nregister(\n"
            "    SettingSpec(\n"
            '        name="f2_fake_setting",\n'
            '        section="memory",\n'
            "        default=1,\n"
            '        kind="int",\n'
            "    )\n"
            ")\n"
        )


def test_docs_checks_pass_on_an_unmodified_temporary_copy(tmp_path: Path) -> None:
    copy = _temporary_copy(tmp_path)
    pages = _generate_pages(copy)
    done = _check_pages(copy, pages)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "docs checks passed" in done.stdout


@pytest.mark.parametrize(
    ("add_fake", "expected"),
    [
        (_add_fake_command, "CLI command `strata f2-fake-command`"),
        (_add_fake_tool, "MCP tool `strata_f2_fake_tool`"),
        (_add_fake_setting, "setting `f2_fake_setting`"),
    ],
    ids=["fake-command", "fake-tool", "fake-setting"],
)
def test_docs_checks_fail_when_the_code_has_an_item_its_page_lacks(
    tmp_path: Path, add_fake, expected: str
) -> None:
    copy = _temporary_copy(tmp_path)
    pages = _generate_pages(copy)  # pages from the code before the fake item exists
    add_fake(copy)  # the code in the temporary copy now has one more item
    done = _check_pages(copy, pages)
    assert done.returncode != 0, done.stdout + done.stderr
    assert expected in done.stdout, done.stdout + done.stderr
    assert "is missing from" in done.stdout


def test_docs_checks_fail_when_a_generated_page_is_missing(build, gen, tmp_path: Path) -> None:
    copy = _temporary_copy(tmp_path)
    pages = _generate_pages(copy)
    (pages / gen.MCP_PAGE).unlink()
    done = _check_pages(copy, pages)
    assert done.returncode != 0
    assert f"{gen.MCP_PAGE} was not produced" in done.stdout


# --- row 3: old versioned docs pages are unchanged ----------------------------------------------


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_old_versioned_docs_pages_are_unchanged(build, gen, tmp_path: Path) -> None:
    versions = _load("docs_versions")
    base = "https://example.test/Strata"

    # The tests' Python has no Sphinx: a stand-in HTML file per page takes the place of its output,
    # as in tests/test_docs_for_agents.py.
    source = tmp_path / "source"
    pages = build.generate(source)
    _, descriptions = build.make_pages()
    site = tmp_path / "site"
    site.mkdir()
    for name in pages:
        page = (site / name).with_suffix(".html")
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_bytes(
            b"<html>\n<head>\n<title>New page</title>\n</head>\n"
            b"<body>\nNew page\n</body>\n</html>\n"
        )
    build.finish(site, pages, descriptions, f"{base}/1.27.0")

    deployed = tmp_path / "pages"
    old = deployed / "1.26.0"
    for name in ("index.html", "reference/index.html", "removed-in-later-version.html"):
        page = old / name
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_bytes(
            (
                "<html>\r\n<head>\r\n<title>Old page</title>\r\n"
                f'<link rel="canonical" href="{base}/1.26.0/{name}" />\r\n'
                f"</head>\r\n<body>\r\nOld content of {name}.\r\n</body>\r\n</html>\r\n"
            ).encode()
        )
    (old / "index.md").write_bytes(
        f'# Old home\n\n<link rel="canonical" href="{base}/1.26.0/" />\n'.encode()
    )
    (old / "img").mkdir()
    (old / "img" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")
    (old / "llms.txt").write_bytes(b"# Old documentation\n")
    before = _snapshot(old)

    assert versions.deploy(site, deployed, "1.27.0", base) == ["1.27.0", "1.26.0"]

    after = _snapshot(old)
    assert set(after) == set(before), "files were added to or removed from the old version"
    canonical = re.compile(rb'<link rel="canonical" href="[^"]*" />\r?\n')
    changed: list[str] = []
    for name, original in before.items():
        current = after[name]
        if current == original:
            continue
        changed.append(name)
        assert name.endswith(".html"), f"{name} changed in the old version"
        original_lines = original.splitlines(keepends=True)
        current_lines = current.splitlines(keepends=True)
        assert len(original_lines) == len(current_lines), f"{name} changed in the old version"
        differences = [(a, b) for a, b in zip(original_lines, current_lines, strict=True) if a != b]
        assert len(differences) == 1, f"{name} changed in the old version"
        a, b = differences[0]
        assert canonical.fullmatch(a) and canonical.fullmatch(b), (
            f"{name} changed beyond its canonical line in the old version"
        )
    # Pages that the new version also has now point at it; the page only the old version has stays.
    assert sorted(changed) == ["index.html", "reference/index.html"]

    generated = ("cli-reference.md", "mcp-tools.md", "settings.md")
    assert set(gen.GENERATED_PAGES) == set(generated)
    for name in generated:
        html = Path(name).with_suffix(".html").as_posix()
        locations = sorted(
            p.relative_to(deployed).as_posix()
            for p in deployed.rglob("*")
            if p.is_file() and p.name in (name, html)
        )
        assert locations == sorted([f"1.27.0/{name}", f"1.27.0/{html}"]), locations
        assert (deployed / "1.27.0" / name).read_bytes() == (site / name).read_bytes()


# --- row 4: nothing is copied by hand -----------------------------------------------------------


def test_the_written_pages_match_the_generators_output(build, gen, tmp_path: Path) -> None:
    dest = tmp_path / "site"
    build.generate(dest)
    for name, lines in gen.generated_pages().items():
        body, _ = build.take_description(list(lines))
        assert (dest / name).read_text(encoding="utf-8") == build._page(body), name


def test_the_generated_pages_are_not_committed_by_hand(gen) -> None:
    for name in gen.GENERATED_PAGES:
        assert not (WEBSITE / name).exists(), f"website/{name} looks hand-maintained"
        assert not (ROOT / name).exists(), f"{name} looks hand-maintained"


def test_every_command_tool_and_setting_in_the_code_is_on_its_generated_page(
    build, tmp_path: Path
) -> None:
    checks = _load("docs_checks")
    pages = build.generate(tmp_path / "site")
    assert checks.check_generated_pages(pages) == []
