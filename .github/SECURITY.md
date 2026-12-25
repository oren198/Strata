# Security Policy

<!-- description: How to report a security problem in Strata privately, and what to keep in mind when assessing one. -->

## Reporting a vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.**

Instead, report them privately using GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability):
go to the repository's **Security** tab → **Report a vulnerability**. This opens
a private channel with the maintainers.

Please include, as far as you can:

- A description of the issue and its impact.
- Steps to reproduce (a minimal proof of concept helps).
- Affected version or commit.

We aim to acknowledge reports within a few days and will keep you updated as we
work on a fix. Please give us reasonable time to address the issue before any
public disclosure.

## Scope notes

Strata runs **locally**. The judge talks to any Anthropic-Messages-compatible
endpoint — OpenRouter by default (`JUDGE_BASE_URL`), or Anthropic directly when
configured. A few things to keep in mind when assessing a report:

- Secrets (e.g. `JUDGE_API_KEY`, or the deprecated `ANTHROPIC_API_KEY`) are read
  from environment variables or a local `.env` file and must never be
  committed. `.env` and `*.db`/`*.sqlite*` files are git-ignored by design.
- The FastAPI surface and Console are intended for **local** use. `strata start` refuses requests
  that another web site caused and `Host` names that are not this machine's own network, and with
  `--require-token` asks for a token; on a non-loopback `--host` it warns that anyone who can reach
  the port can read every scope, change directives and rewrite the fleet, and that traffic is not
  encrypted. Exposing the Console on an untrusted network is still out of the supported
  configuration. An embedding host that serves `strata.app:app` itself is not covered unless it
  calls `protect_console`. Read "What stays open" in
  [Who can reach the Console](https://github.com/oren198/Strata/blob/main/REFERENCE.md#who-can-reach-the-console)
  before reporting something it already lists.

Thanks for helping keep Strata and its users safe.
