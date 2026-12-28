# uptimerobot.json

An alert when one of your UptimeRobot monitors goes down. Nothing shows while
everything is up.

```
[R] OUTAGE
API.EXAMPLE.COM
DOWN 15 MINUTES
```

It can also tell you when e-note-ion itself has a problem; see
[health alerts](../../docs/health-alerts.md#show-it-on-the-board).

## Configuration

Add `uptimerobot` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[uptimerobot]
api_key = "your-uptimerobot-api-key"
```

| Key | Required | Description |
|---|---|---|
| `api_key` | Yes | From [**Integrations & API** → **API**](https://dashboard.uptimerobot.com/integrations). Use the read-only key. The main key also works but can change your account; a monitor-specific key covers one monitor |

The free plan is enough. The integration checks all monitors, 50 per request.

## Display

- **Row 2** is the monitor's name in UptimeRobot, cut with `...` if it's too long.
  If several are down, it's the one that went down first.
- **Row 3** is how long it's been down, rounded down: by the minute up to 10
  minutes, then to 5 minutes, then to whole hours and days.

Paused monitors are ignored.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `status` | Every 5 minutes (`*/5 * * * *`) | 120 s | 120 s | 8 | Hidden |

The alert refreshes every 60 s while showing. Change any of these with a
[schedule override](../README.md#schedule-overrides).

During an outage, the alert shows for 2 minutes of every 5, or longer if nothing
else is waiting. Other content gets the rest, so an integration that `/health`
reported can run again and clear its own alert. After it recovers, the card stays
until its hold ends and something else shows.

## Keeping data current

The integration calls `getMonitors` in UptimeRobot's
[v2 API](https://uptimerobot.com/api/legacy/), which UptimeRobot no longer
updates; it recommends [v3](https://uptimerobot.com/api/v3/). Monitor statuses 8
(seems down) and 9 (down) count as an outage.

The free plan allows 10 requests a minute. The default schedule uses about one.
