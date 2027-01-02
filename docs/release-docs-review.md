# The docs review before a release PR

The step is in [Releasing Strata](releasing.md#before-the-release-pr-review-the-docs). Start an agent
that has not worked on the version, fill in `X.Y.Z`, and give it the prompt below.

```text
Review the docs of Strata X.Y.Z before its release PR is opened. You have not worked on this
version. Report what you find; change no file in the repository.

Work in a clean checkout of `dev`, with version X.Y.Z merged and the version bumped. In a fresh
virtual environment:

    pip install -r website/requirements.txt
    pip install -e .
    python website/docs_build.py

The site is in website/_build/html. Every docs page is there as HTML and as plain Markdown (.md),
and llms.txt lists them. search.html and genindex.html are Sphinx's own pages and have no .md.

Read the version's section of CHANGELOG.md (## X.Y.Z, or ## Unreleased if it has not been renamed
yet). Then read the site, and check:

1. Every user-visible change in that section is described in the docs: a new or changed command,
   flag, setting, tool, route, page, message or default. The release notes pages are the changelog
   itself and don't count as a description.
2. Nothing in the docs describes behaviour that this version or an earlier one removed or changed.
   Check the section's removals and changes one by one, and confirm doubtful statements against
   the code or `--help`. Leave the release notes pages out: they are history.
3. Every number on the "Is Strata right for you?" page (is-strata-right-for-you.md) is one the
   docs state on another page, with the same value and the same meaning.

For each finding give the check (1, 2 or 3), the page and the sentence, the CHANGELOG line or the
code it conflicts with, and what the docs should say. Then list what you did not check. If a check
found nothing, say so and say what you compared.
```
