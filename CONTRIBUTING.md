# Contributing to e-note-ion

Thanks for your interest. This is a small personal project, so contributions are
welcome but selective.

## Filing issues

Check the [issue tracker][issues] for duplicates first, then include:

- for a bug, what you expected and what happened
- your board (Note or Flagship), app version, and how you run it (Docker,
  Unraid, PyPI or source)
- any relevant config, **with keys and secrets removed**

Requests outside the project's scope, such as other display hardware, will be
closed with an explanation.

Report security problems privately instead: see [SECURITY.md](SECURITY.md).

## Pull requests

Open an issue before writing code, so we can agree that the change fits. PRs
without a linked issue may be closed.

Set up a clone (needs Python 3.14 or later and
[uv](https://github.com/astral-sh/uv)):

```bash
uv sync
uv run pre-commit install
```

Before you push, both of these need to pass:

```bash
uv run pre-commit run --all-files              # lint, format, types, security, CVEs, JSON
uv run pytest --cov --cov-report=term-missing
```

Also:

- Add tests for new logic, with HTTP mocked. The
  [integration tests](README.md#integration-tests) call the real APIs.
- Never log a secret, and set `timeout=` on every HTTP call.
- Changes to the app need a version bump. [AGENTS.md](AGENTS.md) says which kind,
  and has the code conventions.
- Adding an integration? Follow the
  [`new-integration`](.agents/skills/new-integration/SKILL.md) guide.

## Content contributions

Your own content lives in `content/user/`, which is git-ignored. To share a
template with everyone, add its JSON file to `content/contrib/` with a setup
guide next to it, starting from
[`TEMPLATE.md`](content/contrib/TEMPLATE.md).

See [`content/README.md`](content/README.md) for the format and schedule, and
[`content/DESIGN.md`](content/DESIGN.md) for layout, color and tone.

[issues]: https://github.com/JasonPuglisi/e-note-ion/issues
