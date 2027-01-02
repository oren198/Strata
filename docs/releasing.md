# Releasing Strata

A release goes from a finished version branch to PyPI in this order. Each step
has an owner. The operator's steps are approvals on GitHub; nobody uploads to PyPI by hand.

1. **Version branch → `dev`.** The architect merges `release/vX.Y.Z` into `dev`
   (`--no-ff`) and runs the full suite on the merged tree, with no deselects.
   `pyproject.toml` and `src/strata/__init__.py` already carry `X.Y.Z`.
2. **Bump the version.** `pyproject.toml`, `src/strata/__init__.py` and both `version` fields
   of `server.json` carry `X.Y.Z` before
   the PR is opened, not after. v1.13.0 reached its release PR still reading 1.12.0, caught
   only because a verification printed `strata.__version__`; the suite checks `server.json`
   against `pyproject.toml`, not `strata.__version__` against the tag.
3. **PR `dev` → `main`.** Factual notes: what shipped, the evidence, the known
   limits. Built from `CHANGELOG.md`'s "Unreleased" section, which is cleared
   once the release ships. The repository ruleset requires an approving
   review; the operator approves, then the PR is merged.
4. **Wait for CI on `main`, then tag.** After the merge, wait for the CI run on main's merge
   commit to finish green (`gh run list --branch main --limit 3`); the PR's CI is not enough.
   Then put a lightweight tag `vX.Y.Z` on that commit and push it.
5. **GitHub Release** for the tag, marked Latest, with the same factual notes.
   Link only to public pages.
6. **Publish is triggered by the Release.** Publishing the Release starts
   `.github/workflows/publish.yml` (trusted publishing, no token). Its `publish` job
   runs in the `pypi` environment, which **waits for an operator approval**
   under Actions. An unapproved run never reaches PyPI. That's why 1.11.0 was
   never published: its run sat waiting and was never approved. After creating
   the Release, check that the run exists and tell the operator it's waiting:
   `gh run list --workflow publish.yml --limit 3`.
7. **Verify on PyPI** once the run succeeds: `pipx install strata-mem==X.Y.Z`
   from a clean `HOME`, then `strata --version` prints `X.Y.Z`. Then republish `server.json`
   to the MCP registry with `mcp-publisher publish`; it needs the operator's login.
8. **Close what shipped, and sync branches.** Compare every open issue in the version's
   milestone with its "Done when": close the shipped ones with a link to the release, and move
   the rest to a later milestone. Fast-forward `dev` (and the version branch, if kept) to `main`.

9. **Lint the merged tree, not only the suite.** CI runs `ruff check src tests` and
   `ruff format --check src tests` over the whole tree; a branch that is clean on its own can
   still merge into a tree that is not. v1.13.0's release PR failed on 11 such errors.
10. **Evidence before claims.** Any measurement a public claim rests on lives in THIS repo,
   verbatim, before the claim is made — `docs/evidence/`, with local paths and key references
   scrubbed. The eval repository is not public, so a link to it is a 404 for every reader (the
   1.11.0 notes hit exactly that).
11. **Check the default judge model id still resolves before tagging.** The wheel-smoke CI step
   makes no network call, so a router outage or a retired model id would surface only in
   `strata doctor`, on a stranger's first run.
12. **Run the strata-evals mechanical suite against the merged tree.** Add it to every
   merged-tree verification, alongside lint and the Strata suite:
   `STRATA_EVALS_STRATA_REPO=<merged tree> PYTHONPATH=<merged tree>/src:src pytest` in
   strata-evals. It is the only check that calls the judge interface from outside this repo. In
   v1.15, P3 passed a new keyword to every `judge()` call; all in-repo fakes were updated, so the
   Strata suite passed, while every out-of-repo judge broke with a 500 on each `/contribute`.
13. **Test the judge path with live-shape responses, not only fake judges.** For any branch that
   changes what the judge returns or how it is parsed, at least one test replays a real captured
   judge response (the raw `tool_use` input from a live call) through the real parse and contribute
   path. In v1.16 P5, every fake-judge test passed, but live qwen output went down an unguarded
   parse branch. The operator evidence was silently dropped, raised contributions were forced to
   decline, and an out-of-vocabulary decision reached the database and returned a 500 on
   `/contribute`. A contribute path must never 500 on a judge verdict: an unexpected decision fails
   closed through the re-ask and the recorded unreadable-judgment decline.
14. **A new judge keyword gets an entry in the tolerant-judge-contract test** (#231,
   `tests/test_v17_231_tolerant_judge_contract.py`). That test derives each judge method's
   real call-site keywords from `strata.app`/`strata.publication` itself — nothing is
   hand-typed — so a new keyword is caught there automatically; it exists as a checklist
   line because the derivation only covers call sites in THIS repo, not an out-of-repo judge,
   which item 12's evals-side sweep is what actually exercises.

## Before the release PR: review the docs

After steps 1 and 2 and before step 3, **an agent that has not worked on the version reviews the
docs.** It builds the docs site and reads it against the version's `CHANGELOG.md` section, and
checks three things: every user-visible change is described, nothing describes removed behaviour,
and every number on the "Is Strata right for you?" page is one the docs state elsewhere. It reports
its findings before the PR is opened. Give it [the prompt](release-docs-review.md), with `X.Y.Z`
filled in.
