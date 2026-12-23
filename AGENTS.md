# e-note-ion

A cron-based content scheduler for Vestaboard split-flap displays: the Note (3×15) and the Flagship (6×22). Content is
JSON, integrations fetch live data, and one worker thread sends messages to the board. People run it from the Docker
image, PyPI, or an Unraid template, usually unattended.

## What matters, in order

When these conflict, the higher one wins. Say so when a change trades one for another.

1. **Security.** The app holds people's API keys, and its webhooks may face the internet. Never log or echo a
   credential, and treat every API response and webhook payload as untrusted: check lengths and characters before
   rendering.
2. **It keeps running.** An exception in a background thread is caught and logged, never swallowed, and never stops the
   scheduler. One broken integration must not affect the others.
3. **Upgrades don't break people.** See Public API.
4. **Few dependencies.** Each one adds attack surface and image size. Raise a heavy one before adding it.

## Public API

These need a major version to break, and a deprecation warning for at least one minor release first:

- the content JSON format, CLI flags, and `config.toml` keys. The app reads no environment variables itself
- webhook actions and payloads, `GET /state`, `GET /health`, and the `[homebridge]` push
- the image's volumes, port, and paths

Integration module signatures and scheduler internals can change freely.

Two sibling repos depend on this one, and CI here can't see them. When a change touches their contract, say so in the PR
and open an issue there:

- [unraid-templates](https://github.com/JasonPuglisi/unraid-templates) mirrors the `Dockerfile`'s volumes, port and
  mount paths. A volume missing there becomes an anonymous one that Unraid discards on update.
- [homebridge-e-note-ion](https://github.com/JasonPuglisi/homebridge-e-note-ion) calls `POST /webhook/scheduler` and
  `GET /state`, and receives the `[homebridge]` push. Its setup guide here is `docs/homebridge.md`.

## What needs the maintainer

Tested fixes, features, docs and dependency updates go through a PR without asking first.

These need a plan posted on the GitHub issue and a 👍 on it from JasonPuglisi, checked through the API, before any code:

- a breaking change, or anything new in the public API
- a new integration
- anything that weakens a security check

Read an issue's comments before working on it: decisions and blockers are there, not in the description. Say when an
issue or comment was written by an AI.

## Checking your work

`uv run pre-commit install` once per clone. Then, for every change:

```bash
uv run pre-commit run --all-files                  # lint, format, types, security, CVEs, JSON
uv run pytest --cov --cov-report=term-missing      # one test: uv run pytest tests/test_quiet.py -k name
```

Don't pass `--cov=.`: it counts the tests themselves and inflates the number.

| Change | Also passes when |
|---|---|
| Integration | `uv run pytest -m integration -v -k <name>` against the real API, with keys in `.env`. Mocks can't catch a changed response |
| Output format or data shape | every test directory was searched for the old format, not just the files you edited |
| Content JSON | it follows `content/README.md` (schedule, priority, hold) and `content/DESIGN.md` (layout, color, tone) |
| `Dockerfile`, or a new root module | `docker build .` works and the image imports every root module, as CI does |
| Config writes | `scripts/docker-config-smoke.py` passes, as CI runs it: `config.toml` is a single-file mount, so it can't be replaced, only rewritten in place |

New logic comes with tests, with HTTP mocked. `test_docs_lint.py` and `test_schedule_lint.py` keep the docs in step.

Integration tests exit with code 5 if any were skipped for a missing key, so a partial run doesn't look like a pass. In
CI they run only on `main`, can't block a merge, and read their keys from the `integration` environment, which PRs
can't reach.

## Changes and releases

Branches are `feat/`, `fix/` or `chore/` plus a short description. PRs are squash-merged, with a label: `enhancement`,
`bug`, `chore`, `security` or `dependencies`. After merging, check the runs on `main` too: that's where releases happen.

**A version bump on main releases after CI succeeds** on that exact commit. If publishing fails, rerun all jobs in
that commit's Auto Release run. It reuses a matching GitHub release, retries the Docker build, and skips files
already on PyPI. Rebuilding an older version leaves `latest` and the floating Docker tags alone. For a failed CI
run, fix or retry CI first. A new commit with an unchanged version won't trigger another release.

If release creation returns HTTP 403 after a later commit changed a workflow, check the tag first. Confirm the
version bump and its full SHA in the successful `main` CI run that triggered Auto Release. Auto Release itself
can show a newer SHA. Set `tag` to the matching `vX.Y.Z` and `sha` to the confirmed bump SHA.
Run `git ls-remote --exit-code --tags origin "refs/tags/$tag"`. Only exit code 2 means the tag is absent.
In that case, run `git push origin "$sha:refs/tags/$tag"` through the authorized Git remote. Verify the
remote tag points to that SHA. Stop on a mismatch. Never move an existing tag.

If the GitHub release is missing, create it with the authorized maintainer account using
`gh release create "$tag" --verify-tag --generate-notes --title "$tag" --latest=false`. Use `--latest` only
for the current version. Set `run_id` to the failed Auto Release run ID and rerun all jobs with `gh run rerun "$run_id"`.

Bump the version in `pyproject.toml`, with
`uv.lock`, in the same PR as the change:

| Bump | For |
|---|---|
| Patch | bug fixes, security fixes, runtime dependency updates |
| Minor | new features |
| Major | breaking changes to the public API |
| None | tests, docs, CI, tooling, dev dependencies |

- **Runtime dependency updates need a release** because the image has them baked in: Docker users get nothing until the
  next one. That includes indirect ones in `uv.lock`. Routine updates can wait for the next release; security fixes
  can't.
- The version hook ignores tests and compares staged changes with the branch point on `origin/main`. A bump
  earlier on the same branch counts. On `release/**` only, run all checks yourself and use `--no-verify`
  for changes that defer the bump to the final release PR.
- **Breaking changes collect on a `release/<version>` branch**, never on `main`, where the next patch release would ship
  them. Each lands there by PR with no bump, then one PR to `main` carries the bump. Keep `auto-release.yml` and the
  integration job limited to `main`. Rebase the branch rather than merging `main` into it.

## Code conventions

Ruff and Pyright enforce most of the style. What they don't:

- **Import `config` inside functions,** as `import config as _config_mod`, so tests can import a module with no
  `config.toml`. Shared modules get underscore aliases: `_vb`, `_media`, `_sched`.
- **Every `requests` call sets `timeout=`.** Prefer `fetch_with_retry` in `integrations/http.py`.
- **`# nosec BXXX  # reason`**, with the reason after a second `#`. Bandit reads everything before it as rule IDs, and
  an ID it doesn't recognize turns off every rule on that line. Use Bandit's ID (`B311`), not Ruff's (`S311`).
- **Runtime state modules** (`public.py`, `quiet.py`) expose `set_<name>(bool)` and `is_<name>()`, saved under
  `[scheduler]` in `config.toml`. New ones do the same.
- Actions are pinned to full commit SHAs with a version comment.
- Dependabot's patch and minor updates merge themselves once a month, and security fixes right away. Those merges don't
  release: they ship with the next version. A security fix also opens an issue asking for one. New major versions are
  taken by hand during maintenance.

## Where things are

- `content/README.md`: the content format, priorities and schedule map. `content/contrib/<name>.md`: each integration's
  setup, and how to refresh any data built into it.
- `docs/`: guides for people running the app. `MIGRATIONS.md`: steps between major versions.
- `.agents/skills/`: procedures, in the open [Agent Skills](https://agentskills.io) format. `new-integration` adds an
  integration; `health-review` audits the project. Each has a symlink in `.claude/skills/`, which Claude Code needs.
