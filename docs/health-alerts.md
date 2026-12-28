# Health

e-note-ion keeps track of whether each integration, and the board itself, is
working. You can:

- [check `GET /health`](#get-health) yourself or from a monitoring service
- [get a push](#push-alerts) when the overall status changes
- [show it on the board](#show-it-on-the-board) through UptimeRobot

The log also has a summary every hour.

## `GET /health`

This needs the [webhook listener](webhook-reverse-proxy.md#turn-it-on). Send the
`health` secret from the log as an `X-Webhook-Secret` header, or as
`?secret=<secret>`:

```bash
curl -H "X-Webhook-Secret: <health secret>" http://<host>:8080/health
```

| Status | Meaning |
|---|---|
| `200` | Everything is `healthy`, or `unknown` because nothing has run yet |
| `503` | Something is `degraded`, `overdue` or `error` |
| `401` | The secret is missing or wrong |

A monitor that only checks status codes works without reading the body. `HEAD`
requests work too.

```json
{
  "status": "healthy",
  "uptime_seconds": 3600,
  "vestaboard": {
    "status": "healthy",
    "last_success": "2026-01-01T12:00:00.123456+00:00",
    "last_expected_empty": null,
    "last_error": null,
    "last_error_message": null,
    "last_locked": "2026-01-01T07:00:00.123456+00:00",
    "locked_events": 2,
    "success_rate": 1.0,
    "total_events": 10,
    "registered_at": "2026-01-01T06:00:00.123456+00:00",
    "expected_interval": null,
    "last_activity": "2026-01-01T12:00:00.123456+00:00"
  },
  "integrations": {
    "weather": {
      "status": "healthy",
      "last_success": "2026-01-01T12:00:00.123456+00:00",
      "last_expected_empty": null,
      "last_error": null,
      "last_error_message": null,
      "last_locked": null,
      "locked_events": 0,
      "success_rate": 1.0,
      "total_events": 10,
      "registered_at": "2026-01-01T03:00:00.123456+00:00",
      "expected_interval": 3600.0,
      "last_activity": "2026-01-01T12:00:00.123456+00:00"
    }
  }
}
```

The `vestaboard` target covers the startup board read and message delivery. A
network failure at startup leaves scheduled jobs running. If the display worker
stops, `vestaboard` reports `error` until you restart the scheduler. `integrations` has each one used by the
content you've loaded, plus any with events from the last 7 days, even if you've
since turned it off. The top-level `status` is the worst of them all.

### Statuses

Each status comes from the last 20 events:

| Status | Meaning |
|---|---|
| `healthy` | At least 70% worked, only one failed, or the last 3 all worked |
| `degraded` | Two or more failed, and fewer than 70% worked |
| `overdue` | Its schedule hasn't fired for twice its longest normal gap |
| `error` | They all failed, at least twice, or a key was rejected at startup |
| `unknown` | Nothing has been recorded yet, or the only run so far failed |

- **One failure doesn't count,** so a brief problem at a service isn't an outage.
  Something that runs once a day and is really broken shows up on its second try.
- **Having nothing to show counts as working,** such as no events today or
  nothing playing. It's recorded as `last_expected_empty`.
- **A locked board isn't a failure.** Vestaboard answers `423` during its own
  quiet hours. Those are counted in `locked_events`, and left out of
  `success_rate` and `total_events`.
- `expected_interval` is that longest gap, in seconds. It's `null` for the board
  and for anything that only gets webhooks, which can't be `overdue`.

At startup, the app checks the keys for BART, Discogs, Parcel, UptimeRobot and
YNAB, if their content is loaded. It also checks TMDb whenever its key is set. A
rejected key (`401` or `403`) shows as an `error` right away, even after a good
history, until that integration works again. The app keeps running.

### History

Events are kept for 7 days in `data/health.jsonl`, so they survive a restart. In
Docker, mount a volume at `/app/data` to keep them when you replace the container
too, as in the [quick start](../README.md#quick-start-with-docker).

## Push alerts

Set `alert_url` and the app sends a request whenever the overall status changes.
This doesn't need the webhook listener.

```toml
[health]
alert_url = "https://ntfy.sh/my-private-topic"
alert_secret = "a-long-random-string"   # optional, sent as X-Webhook-Secret
alert_confirm_seconds = 120             # optional, 120 is the default
```

It's a `POST` with this JSON:

```json
{
  "previous": "healthy",
  "current": "error",
  "uptime_seconds": 84213,
  "unhealthy": {
    "bart": {
      "status": "error",
      "last_error": "2026-09-06T21:04:11.123456+00:00",
      "last_error_message": "BART: departures request failed — ...",
      "success_rate": 0.0
    }
  }
}
```

`unhealthy` lists affected integrations and the board itself under `vestaboard`,
with the same fields as `/health` (shortened here). The hourly log also names
overdue integrations.

**When it sends.** The app checks every 60 seconds, and a new status has to last
for `alert_confirm_seconds` before it's reported. That way, one failed run that
recovers doesn't send two alerts. Even at `0`, a change has to show up in two
checks in a row.

**After a restart,** an existing problem starts the same confirmation timer.
The first confirmed alert uses `healthy` as its previous status. If the problem
clears before confirmation, neither a failure nor a recovery alert is sent.

**If the alert fails,** it's tried once more after a timeout (5 seconds),
connection error or server error, then logged. It never holds up the board. The
secret isn't logged, and addresses in the error are shortened to the host.

### ntfy

Free, with no account. Anyone who knows the topic name can read it, so pick one
that's hard to guess. The message is the raw JSON.

```toml
[health]
alert_url = "https://ntfy.sh/e-note-ion-a8f3c1d9"
```

### Home Assistant

Create an automation with a webhook trigger, then:

```toml
[health]
alert_url = "https://ha.example.com/api/webhook/e-note-ion-health"
```

Use `{{ trigger.json.current }}` and `{{ trigger.json.unhealthy }}` in the
automation.

### Slack, Discord and Pushover

These don't accept this JSON directly:
[Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)
needs a `text` field,
[Discord](https://docs.discord.com/developers/resources/webhook) needs `content`
or similar, and Pushover needs its own token and message fields. Point
`alert_url` at something that reshapes it first, such as a Home Assistant
automation or a Cloudflare Worker.

## Check from an iPhone

This Shortcut reads `/health`, and needs no `[health]` settings:

1. Add **Get Contents of URL**, with method `GET` and the URL
   `https://<your-host>/health?secret=<health secret>`.
2. Add **Get Dictionary Value** for the key `status`.
3. Add **If**: `status` *is not* `healthy`.
4. Inside it, add **Show Notification**: "Vestaboard health: `status`".
5. Run it from a **Personal Automation** at the times you want.

## Show it on the board

[UptimeRobot](https://uptimerobot.com) can watch `/health`, and the
[`uptimerobot`](../content/contrib/uptimerobot.md) integration shows any monitor
that's down. Together, a broken integration ends up on the board:

```
[R] OUTAGE
E-NOTE-ION
DOWN 25 MINUTES
```

1. Add `uptimerobot` to `content_enabled` and set its `api_key`.
2. In UptimeRobot, add an HTTP(S) monitor for
   `https://<your-host>/health?secret=<health secret>`.
3. Give it a short name. It has to fit on one row, so `E-NOTE-ION` works well.

Before you do:

- **`/health` has to be reachable from the internet.** See
  [Webhooks](webhook-reverse-proxy.md#do-you-need-https).
- **UptimeRobot stores the secret,** and it may show in their logs. It's in the
  URL because custom headers need a [paid plan](https://uptimerobot.com/pricing/).
  Use the `health` secret, which can't do anything else.
- **The board says that something is wrong, not what.** Look at `/health` for
  that.

If you'd rather not expose anything, use [push alerts](#push-alerts): they only
go outward.
