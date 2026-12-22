# <name>.json

What it shows and when, in one or two sentences.

```
[G] EXAMPLE
WHAT THE BOARD
LOOKS LIKE
```

## Requirements

Accounts, subscriptions, hardware or network access someone needs first. Leave
this section out if there are none.

## Configuration

Add `<name>` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[<name>]
key_name = "value"
```

| Key | Required | Description |
|---|---|---|
| `key_name` | Yes | What it is and where to get it |
| `other_key` | No | What it changes. Default: `value` |

Follow with setup steps that need more than a table cell: creating an app,
signing in, pointing a webhook at the board.

## Display

What each row means, and what shows when there's nothing to report.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `<template>` | Daily at 08:00 (`0 8 * * *`) | 600 s | 1800 s | 5 | Shown |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Add only what's specific
to this integration, such as how it behaves next to other content.

## Keeping data current

What can go stale (hardcoded codes, tokens, API versions), where the
authoritative source is, and what to update.
