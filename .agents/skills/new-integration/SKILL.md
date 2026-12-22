---
name: new-integration
description: Adds an integration to e-note-ion, from module to content, docs and tests. Use to add a data source or webhook, or to change an integration between polling and webhooks.
license: MIT
compatibility: Requires uv and git. Live checks need the integration's keys in .env.
---

# Add an integration

A new integration needs an approved plan first: see "What needs the maintainer" in `AGENTS.md`. The code conventions are
there too.

Start from the closest existing one:

| Shape | Copy from |
|---|---|
| Polls an API | `integrations/bart.py` |
| Polls, with metadata lookups | `integrations/trakt.py` |
| Webhook that tracks playback state | `integrations/plex.py` |
| Webhook with a credential per sender | `integrations/message.py` |
| Google sign-in (OAuth device flow) | `integrations/youtube.py`, using `integrations/google.py` |

Use a webhook when the source can push events, and polling otherwise. Don't do both for the same data.

## What to change

1. **`integrations/<name>.py`**, starting with a comment that lists its config keys.
2. **`scheduler.py`:** add it to `_KNOWN_INTEGRATIONS`. If it's a webhook that should get a credential on first start,
   add it to `_WEBHOOK_AUTOGEN` too.
3. **`content/contrib/<name>.json`:** choose the schedule, priority, hold and timeout with `content/README.md`, and the
   layout with `content/DESIGN.md`.
4. **`content/contrib/<name>.md`,** from `TEMPLATE.md`.
5. **`content/README.md`:** the integrations table, the template mapping table and the schedule map.
6. **`config.example.toml`:** a `[<name>]` block with every key.
7. **`tests/test_<name>.py`,** with HTTP mocked.
8. **`tests/integrations/test_<name>_integration.py`** if it calls an API, marked `@pytest.mark.integration` and
   `@pytest.mark.require_env('VAR', ...)`.
9. **Test keys,** if it needs any: `_INTEGRATION_VARS` in `tests/integrations/conftest.py`, the integration job in
   `ci.yml` (`secrets.X`, or `vars.X` if it isn't sensitive), `.env.example`, and the README's key table. Then ask the
   maintainer to add the values to the `integration` environment on GitHub, not to the whole repo.

It's a new feature, so bump the minor version. `test_docs_lint.py` and `test_schedule_lint.py` catch most of the pieces
if you forget them.

## Polling

```python
def get_variables() -> dict[str, list[list[str]]]:
  """Map each variable to its options, each a list of lines."""
```

When there's nothing to show, raise `IntegrationDataUnavailableError(msg, expected=True)`: it's normal, and logged
quietly. For an outage use `expected=False`. A second data source in the same module is `get_variables_<flavor>`,
selected in the JSON with `"integration_fn"`.

If it has a key, add `preflight()`: one cheap signed-in call, passed to `raise_for_credentials(response, '<name>')`.
Only 401 and 403 mean a bad key. Timeouts, server errors and empty results must not fail it, because `/health` reports
the result as a broken credential. Skip the check when the integration is optional and not configured, as `tmdb.py`
does.

## Webhooks

```python
def handle_webhook(payload: dict[str, Any], credential_name: str | None = None) -> WebhookMessage | None:
  """Return a message to show, or None to ignore the event."""
```

The payload is untrusted. `WebhookMessage` in `scheduler.py` documents its fields. The usual combinations:

- **Something changed right now:** `interrupt=True`
- **Playback, shown until it stops:** `indefinite=True`, with `hold` as the safety limit
- **It stopped:** `interrupt_only=True`, which clears the board and shows nothing new
- **Only the latest event matters:** `supersede_tag='<name>'`

## Before the PR

Run the checks in `AGENTS.md`, including the live test. Then look at the real output on a virtual board or in the logs:
a test can pass on text that reads badly on 15 columns.
