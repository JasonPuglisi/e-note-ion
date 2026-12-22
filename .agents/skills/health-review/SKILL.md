---
name: health-review
description: Audits e-note-ion for drift that CI can't see, such as stuck dependency updates, expired test credentials, sibling repos and stale workarounds. Use for a health check, audit or project review, and before a minor or major release.
license: MIT
compatibility: Requires uv, git, network access, and the gh CLI signed in to JasonPuglisi/e-note-ion.
---

# Health review

CI already covers lint, types, known CVEs, tests, and docs that tests check. This is for what it misses. Change nothing
until you've confirmed a finding in the code: tools and subagents both report problems that aren't there.

## 1. GitHub

```bash
R=JasonPuglisi/e-note-ion
gh run list --branch main --limit 15
gh pr list --author app/dependabot --json number,title,createdAt,mergeStateStatus
gh api "repos/$R/code-scanning/alerts?state=open" --jq '.[] | [.rule.id, .most_recent_instance.location.path] | @tsv'
gh api "repos/$R/dependabot/alerts?state=open" --jq '.[] | [.security_vulnerability.package.name, .security_advisory.severity] | @tsv'
gh api "repos/$R/rulesets/13082160" --jq '.rules[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context'
```

- **Dependabot's PRs should merge themselves within a day,** so an older one is a finding. If it's green but `BLOCKED`, a
  required check never ran on it. If it's red, find out why: several PRs that each fix one CVE
  can block each other, because `pip-audit` fails each one on the rest. One `uv lock --upgrade` PR clears them.
- Look at every workflow, including the one GitHub manages (dependency submission).
- The ruleset's required checks must match the job names in `ci.yml`, or they stop protecting `main`.

## 2. Integration tests

1. Refresh the keys in `.env` and the GitHub `integration` environment from the running deployment. They drift
   separately. `TRAKT_ACCESS_TOKEN` lasts 7 days, so copy it right before step 2. The Trakt tests pass with an
   expired one on purpose, so a pass doesn't prove the token works (#667 removes the need for it).
2. Run `uv run pytest -m integration -v` and **read the warnings**. A deprecation warning from a live API is a finding
   even when every test passes.
3. Check that the latest `integration` job on `main` ran its tests instead of skipping them. It can't block a merge, so
   nobody is told when it breaks.

## 3. Drift

- **Sibling repos:** the plugin's client still matches the webhook, `/state` and push formats, and both repos have green
  CI and no stuck updates.
- **Config keys:** every key in `config.example.toml` is read by the code, and every key the code reads is there. A
  documented key that does nothing is worse than an undocumented one.
- **Workarounds:** for each comment that cites an upstream issue, check whether it has closed.
- **Built-in data:** each `content/contrib/<name>.md` has a "Keeping data current" section where its integration needs
  one. Follow it.
- **Suppressions:** `uv run bandit -c pyproject.toml -r .` reports `Total lines skipped (#nosec): 0` and no "Test in
  comment" warnings. To remove one, delete it and run Bandit again: its "no failed test" warning also appears on
  suppressions that are needed.
- **Agent docs:** run the commands in `AGENTS.md` and these skills, and cut what is wrong or no longer needed.
- **Issues:** close what's done or superseded, with a note, and only on clear evidence.

## Report

Fix small things in one PR. File an issue for each larger one, or one tracking issue with sub-issues if there are more
than three. Finish with what you found, what you fixed, what you skipped, and any false alarms worth remembering.
