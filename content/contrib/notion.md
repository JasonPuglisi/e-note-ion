# notion.json

Notifications from Notion database automations, sent to the board by webhook.

```
[W] NOTION
DEPLOY FAILED
CHECK THE LOGS
```

## Requirements

- A paid Notion plan. Webhook actions aren't available on the free plan
  ([Notion's docs](https://www.notion.com/help/webhook-actions)).
- An endpoint reachable from the internet, because Notion's servers call it. See
  [webhook TLS setup](../../docs/webhook-reverse-proxy.md).

You don't need a Notion API key.

## Configuration

### 1. Turn on the webhook

Add this to `config.toml` and restart:

```toml
[webhook]
bind = "0.0.0.0"  # accept connections from other machines and from Docker
```

Copy the secret from the log. The first start prints it once, after `Webhook
credential auto-generated for 'notion'`. To get a new one, delete
`[webhook.credentials.notion]` and restart.

It doesn't need to be in `content_enabled`.

### 2. Set up the database

The board reads five properties, by exact name:

| Property | Type | Required | What it does |
|---|---|---|---|
| `message` | Title | Yes | The text to show |
| `urgent` | Checkbox | No | When checked, replaces ordinary content right away |
| `tag` | Select | No | A new notification replaces a waiting one with the same tag. Untagged ones replace each other |
| `header` | Text | No | Replaces `NOTION` at the top. Up to 13 characters fit on a Note and 20 on a Flagship |
| `color` | Select | No | The header's square: `red`, `orange`, `yellow`, `green`, `blue`, `violet` or `white` (default) |

### 3. Add the automation

1. In the database, create an automation and choose a trigger.
2. Add the **Send webhook** action.
3. URL: `https://<your-host>/webhook/notion`
4. Add a custom header: `X-Webhook-Secret` with your secret.
5. Choose the properties to send: `message`, and any of the others you use.

If a webhook fails, Notion pauses the automation until you turn it back on.

## Display

The header is `[W] NOTION` unless you set `header` or `color`. Use them to show
how serious something is, or which automation sent it: `[R] ALERT`, `[G] DEPLOY`.
A long header is cut with `...`, and an unknown color shows as white.

Each line of the message gets one row. A line that's too long is cut with `...`,
not wrapped, so keep lines to 15 characters on a Note or 22 on a Flagship. Lines
past the bottom of the board are dropped. Color codes aren't interpreted: `[R]`
shows as `R`.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `notification` | When a webhook arrives | 120 s | 120 s | 7 | Hidden |

`hold`, `timeout`, `priority` and `private` can be changed with a
[schedule override](../README.md#schedule-overrides).

**Notifications are easy to miss with the defaults.** A regular one waits for
whatever is showing to finish, and is dropped after 2 minutes. Most content holds
for 5 to 20 minutes. To make sure they show, raise the timeout:

```toml
[notion.schedules.notification]
timeout = 1800
```

or check `urgent`. Even urgent ones wait for content at priority 8 or above, such
as BART, an outage or Plex.

## Sending from something else

Any client can use the endpoint if it sends the same shape as Notion:

```json
{
  "data": {
    "properties": {
      "message": {"title": [{"plain_text": "Deploy failed\nCheck the logs"}]},
      "urgent": {"checkbox": true},
      "tag": {"select": {"name": "deploys"}},
      "header": {"rich_text": [{"plain_text": "Alert"}]},
      "color": {"select": {"name": "red"}}
    }
  }
}
```

Only `message` is required. `\n` starts a new row. If there are several
`plain_text` pieces, they're joined. An empty tag name (`""`) means the
notification never replaces another.

A `200 Discarded` response means the message was missing or empty.

## Keeping data current

If Notion changes what its webhook action sends, compare it with the shape above
and update `integrations/notion.py`:
https://www.notion.com/help/webhook-actions
