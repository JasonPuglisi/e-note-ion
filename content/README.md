# Content

These JSON files define what the board shows, and when. Restart the app to pick
up changes.

## Directories

- **`contrib/`**: bundled content, off by default. To contribute, open a pull
  request adding a `.json` file and a `.md` guide, starting from
  [`TEMPLATE.md`](contrib/TEMPLATE.md).
- **`user/`**: your own content, on by default and git-ignored. To version it,
  keep it in a private repository, and mount that at `/app/content/user` (Docker)
  or symlink it here.

## Content filter (`content_enabled`)

`content_enabled` under `[scheduler]` in `config.toml` picks which files run, by
name without `.json`, from both directories:

| Value | What runs |
|---|---|
| _(absent)_ | All of `user/`, none of `contrib/` |
| `["*"]` | Everything in both |
| `["bart", "my_quotes"]` | Only those files, from either directory |
| `[]` | Nothing |

This only affects templates with a `cron`. Webhooks work without being listed:
`plex`, `message`, `notion`, `scheduler`, and the date logging in `diving`.

## Content file format

A file holds one or more named templates, each with its own schedule and display
settings:

```json
{
  "templates": {
    "my_message": {
      "schedule": {
        "cron": "0 8 * * *",
        "hold": 600,
        "timeout": 600
      },
      "priority": 5,
      "private": false,
      "truncation": "word",
      "templates": [
        { "format": ["GOOD MORNING", "{quip}"] }
      ]
    }
  },
  "variables": {
    "quip": [
      ["HAVE A", "GREAT DAY"],
      ["YOU GOT", "THIS"]
    ]
  }
}
```

In `schedule`:

| Field | Required | Description |
|---|---|---|
| `cron` | Yes, unless `webhook` is `true` | Five-field cron expression. See [Cron](#cron). |
| `hold` | Yes | Seconds the message stays on the board before the next one can show. A whole number, 0 or more. Bundled content needs at least 30. |
| `timeout` | Yes | Seconds the message can wait in the queue before it's dropped. A whole number, 0 or more. |
| `refresh_interval` | No | Seconds between updates while the message is up, at least 30. Only for [integration templates](#integration-templates). Updates continue after the hold, until something else shows. |

In the template:

| Field | Required | Description |
|---|---|---|
| `priority` | Yes | Whole number, 0–10. Higher goes first when several are waiting. |
| `templates` | Yes | List of `{"format": [...]}` layouts. Each time it runs, one is chosen at random. |
| `private` | No | `true` hides it in public mode (`[scheduler] public = true`). Default: `false`. |
| `truncation` | No | What to do with text that doesn't fit. See [Wrapping and truncation](#wrapping-and-truncation). Default: `hard`. |
| `integration` | No | Integration that supplies the variables |
| `integration_fn` | No | Function to call on it. Default: `get_variables`. |
| `webhook` | No | `true` if webhooks trigger it, which makes `cron` optional |

If one template is invalid, the whole file is skipped with a warning in the log.
A missing `templates` list isn't caught until the template runs, and then fails
every time.

### Cron

The app uses APScheduler, which differs from Unix cron in two ways:

- **Name the days:** write `mon-fri`, not `1-5`. Numbers start at 0 for Monday,
  so `1-5` runs Tuesday to Saturday. `7` is an error.
- **Day of month and day of week must both match.** `0 9 1 * mon` only runs when
  the 1st is a Monday.

Times are in `[scheduler] timezone`.

### Variables

`{variable}` is replaced with an option from `variables`, chosen at random. Each
option is a list of lines:

- An entry that's only `{variable}` becomes all of the option's lines.
- Inside other text, `{variable}` becomes just the first line.
- An unknown variable becomes empty text.

`{{` and `}}` stop a name from being replaced, but the board has no braces, so
they don't show.

### Color squares

`[R]` `[O]` `[Y]` `[G]` `[B]` `[V]` `[W]` `[K]` each show one color square: red,
orange, yellow, green, blue, violet, white, black. To show the letter instead,
double the brackets: `[[G]]` shows `G` with a blank on each side.

### Text handling

Before text goes on the board:

- letters become uppercase, and lose their accents
- curly quotes, dashes and `…` become `'`, `"`, `-` and `...`
- any other character the board doesn't have is removed
- repeated spaces become one, and spaces at either end are removed, so you can't
  align text with spaces

[DESIGN.md](DESIGN.md#character-set) lists the characters the board has.

### Wrapping and truncation

Text from an API doesn't need to be fitted to the board first. `truncation` sets
what happens to a line that's too long:

| Mode | Behavior |
|---|---|
| `hard` (default) | Wraps at spaces. A single word that's too long is cut. |
| `word` | The same as `hard` today |
| `ellipsis` | Doesn't wrap. Each line stays on one row, cut to end in `...`. |
| `wrap_ellipsis` | Wraps at spaces. If there are too many rows, the last one ends in `...`. |

Rows that don't fit on the board are dropped.

### Integration templates

Add `"integration": "<name>"` to use live data. Its variables are fetched when the
message is about to show, not when its cron fires:

```json
{
  "templates": {
    "my_integration_template": {
      "schedule": { "cron": "*/5 * * * *", "hold": 60, "timeout": 60 },
      "priority": 8,
      "integration": "my_integration",
      "templates": [
        { "format": ["{line_1}", "{line_2}"] }
      ]
    }
  }
}
```

These come from the integration's `get_variables()`, and replace the file's own
`variables`. Use `integration_fn` when an integration has more than one source,
such as Trakt's `get_variables_calendar` and `get_variables_watching`.

If there's nothing to show, or the fetch fails, the message is skipped.

### Content categories

Every template belongs to one of six categories. Start with the category: it
gives you a priority range.

| Category | Usual priority | What it's for |
|---|---|---|
| **Personal** | 9 | Uniquely yours, such as pet feeding times or your own birthday. Shows first, and doesn't count toward the [hold budget](#hold-budget), so keep it to 600 s. `birthdays.self` holds for an hour on purpose. |
| **Social** | 6–8 | People: friend messages (8), other people's birthdays (6). A direct message matters more than information. |
| **Logistics** | 5–8 | Things to act on today: weather and calendar (5), transit and outages (8). Higher when timing matters. |
| **Hobbies** | 3–5 | Leisure and personal stats: diving conditions, vinyl (5), net worth, server status (3). Daytime only. |
| **Entertainment** | 4–8 | Playing right now is high (Plex, 8). Planning ahead is low (Trakt next up, 4). |
| **Ambient** | 3–4 | Mood, such as good morning and good night. No loss if it's skipped on a busy day. |

**Existing template mapping:**

| Template | Category | Priority |
|---|---|---|
| `birthdays.self` | Personal | 9 |
| `message.notification` | Social | 8 |
| `notion.notification` | Social | 7 |
| `birthdays.today` | Social | 6 |
| `bart.departures` | Logistics | 8 |
| `weather.conditions` | Logistics | 5 |
| `calendar.today` | Logistics | 5 |
| `diving.conditions` | Hobbies | 5 |
| `discogs.morning_spin` | Hobbies | 5 |
| `diving.last_dive` | Hobbies | 3 |
| `uptimerobot.status` | Logistics | 8 |
| `plex.now_playing`, `plex.paused`, `plex.stopped` | Entertainment | 8 |
| `trakt.watching` | Entertainment | 7 |
| `trakt.calendar`, `trakt.next_up` | Entertainment | 4 |
| `parcel.deliveries` | Logistics | 5 |
| `qbittorrent.status` | Hobbies | 3 |
| `unraid.status` | Hobbies | 3 |
| `ynab.net_worth` | Hobbies | 3 |
| `youtube.live` | Entertainment | 4 |
| `morning_night.good_morning`, `morning_night.good_morning_september`, `morning_night.good_night` | Ambient | 4 |

### Priority guidelines

Priority decides which waiting message shows first. It doesn't change when a
template runs. When two are equal, the one that was queued first wins.

| Level | Range | Use it for |
|---|---|---|
| Background | 0–2 | Decoration |
| Default | 3–5 | Normal scheduled content. Most templates belong here. |
| Elevated | 6–7 | Time-sensitive but not urgent. Goes ahead in the queue, but doesn't cut a message short. |
| High | 8–9 | Alerts and anything that should be seen promptly. **Replaces a message below 8 once that one has been up for `min_hold` (60 s by default).** |
| Maximum | 10 | One template that always goes first |

A message with priority 8 or higher always gets its full hold. Even a 10 waits
for it. The exception is an update to the same thing, such as a Plex pause
replacing now playing.

- **Only raise priority for a real conflict.** If everything is 8–10, nothing is.
- **Set `timeout` to how long the message stays relevant,** at any priority. Late
  is often worse than never.
- **Tune your own board in `config.toml`,** not the JSON. See
  [Schedule overrides](#schedule-overrides).

### Schedule overrides

Change any template from `config.toml`, without editing its file:

```toml
[bart.schedules.departures]
cron = "*/5 6-8 * * mon-fri"   # start at 6:00 instead of 7:00
hold = 180
timeout = 90
priority = 9
refresh_interval = 120
private = true                 # hide in public mode, or false to show
# disabled = true              # turn this template off
```

The section is `[<file>.schedules.<template>]`, using the content file's name:
`birthdays.json` is `[birthdays.schedules.today]`, even though it uses the
`calendar` integration. Anything you leave out keeps the JSON value.

Webhook templates only use `hold`, `timeout`, `priority` and `private`. Setting
`disabled = true` stops scheduled runs and logs a warning if the webhook
remains active.

Calendar events can also turn templates on and off. See
`[scheduler.calendar_schedule]` in
[`config.example.toml`](../config.example.toml).

## Schedule coordination

Templates share one board. Use this section to choose `cron`, `hold` and
`timeout` for a new one.

### Time-of-day zones

| Zone | Hours | Character | What shows |
|---|---|---|---|
| Morning start | 07:00–08:00 | Gentle context | Weather, good morning, diving conditions (07:15) |
| Commute | 07:00–09:00 weekdays | BART owns this | BART (8). Other content fills any gaps. |
| Morning anchor | 08:00 | Personal ritual | Personal content (9) first, then weather and the Trakt calendar |
| Morning context | 08:30 | Routine check-in | Calendar, vinyl |
| Late morning | 09:00–noon | Quiet period | Birthdays, packages, last dive, qBittorrent, net worth, Unraid |
| Midday | noon–16:00 | Background | Trakt next up (12:00), diving conditions (12:15), YouTube (12:45), packages (15:15) |
| Afternoon | 16:00–20:00 | Transition | Trakt calendar (16:00), diving conditions (16:15) |
| Evening anchor | 20:00 | Personal ritual | Personal content (9) first, then weather, Trakt next up and YouTube (20:45) |
| Wind-down | 21:00–22:00 | Closing mood | Weather, good night |
| Quiet hours | ~22:00–07:00 | Board still, if you use quiet mode | Templates keep running, and the board wakes with the latest message |

Weather runs every hour and the calendar every half hour, all day.

Avoid adding overnight templates unless something has to be ready by 07:00.

### Schedule map

| Slot | Template | Category | Pri | Hold | Timeout | Notes |
|---|---|---|---|---|---|---|
| `7:00` daily | `morning_night.good_morning` | Ambient | 4 | 300 s | 3600 s | Queues behind weather; morning integration skips Sep 21 — static September variant fires instead |
| `7:00` Sep 21 | `morning_night.good_morning_september` | Ambient | 4 | 300 s | 3600 s | Static; sole morning message on Sep 21 |
| `:00` every hour | `weather.conditions` | Logistics | 5 | 600 s | 1800 s | Fires first in every `:00` slot |
| `:15` at 07/12/16 | `diving.conditions` | Hobbies | 5 | 600 s | 1800 s | Refresh 1800 s; dedicated `:15` slot avoids `:00` weather |
| `8:00` daily | `birthdays.self` | Personal | 9 | 3600 s | 7200 s | Private; no-op on non-birthday days; dominates the display for 1 h on birthday — intentional |
| `:00` at 08/16 | `trakt.calendar` | Entertainment | 4 | 1200 s | 1800 s | Private; queues behind weather |
| `:30` every hour | `calendar.today` | Logistics | 5 | 300 s | 1800 s | Private |
| `8:30` daily | `discogs.morning_spin` | Hobbies | 5 | 600 s | 3600 s | Queues behind calendar at `:30` |
| `9:00` daily | `birthdays.today` | Social | 6 | 600 s | 3600 s | Private; queues behind weather; no-op when no birthdays |
| `:15` at 09/15 | `parcel.deliveries` | Logistics | 5 | 600 s | 1800 s | Private; no-op when no active deliveries |
| `10:00` daily | `diving.last_dive` | Hobbies | 3 | 300 s | 3600 s | Private; queues behind weather; skipped when no dive date recorded |
| `10:45` daily | `qbittorrent.status` | Hobbies | 3 | 300 s | 3600 s | Private; solo slot; skipped when nothing seeding |
| `11:15` daily | `ynab.net_worth` | Hobbies | 3 | 300 s | 3600 s | Private; solo `:15` slot |
| `11:45` daily | `unraid.status` | Hobbies | 3 | 300 s | 3600 s | Private; solo `:45` slot |
| `:00` at 12/20 | `trakt.next_up` | Entertainment | 4 | 1200 s | 1800 s | Private; noon = plan for evening, 20:00 = settle in |
| `21:00` daily | `morning_night.good_night` | Ambient | 4 | 300 s | 3600 s | Moon phase visual; queues behind weather |
| `*/5` 07–08 Mon–Fri | `bart.departures` | Logistics | 8 | 290 s | 60 s | Refresh 60 s; dominates weekday mornings |
| `*/3` 07–23 daily | `trakt.watching` | Entertainment | 7 | 180 s | 120 s | Private; refresh 30 s; no-op when not watching |
| `:45` at 12/20 | `youtube.live` | Entertainment | 4 | 300 s | 3600 s | Private; no-op when nothing live |
| webhook only | `plex` (3 templates) | Entertainment | 8 | 14400 / 60 s | 30 s | Private; now playing and paused stay up until the next Plex event or the hold limit; interrupts on state change |
| webhook only | `message.notification` | Social | 8 | 120 s | 600 s | Private; replaces a hold below priority 8 after `min_hold`; waits for the rest |
| webhook only | `notion.notification` | Social | 7 | 120 s | 120 s | Private; queues normally |
| `*/5` daily | `uptimerobot.status` | Logistics | 8 | 120 s | 120 s | Private; refresh 60 s; no-op when all monitors up; the short hold leaves the board free for other templates during an outage |

"Private" means it's hidden in public mode. "No-op" and "skipped" both mean
nothing shows.

### Hold budget

Templates that run at the same time show one after another. Keep their
**combined holds** to **1800 s (30 min) at most**, so they don't run into the next
slot.

Personal content (priority 9 and up) and sub-hourly templates don't count.

The fullest slots today:

- 08:00 and 16:00: weather 600 s + trakt.calendar 1200 s = **1800 s**
- 12:00 and 20:00: weather 600 s + trakt.next_up 1200 s = **1800 s**
- 09:00: weather 600 s + birthdays.today 600 s = **1200 s**
- 07:00: weather 600 s + good_morning 300 s = **900 s**
- 08:30: calendar 300 s + discogs 600 s = **900 s**
- 10:00: weather 600 s + diving.last_dive 300 s = **900 s**
- 21:00: weather 600 s + good_night 300 s = **900 s**

`tests/test_schedule_lint.py` checks this on every `pytest` run. It only compares
templates with the same minute, so check for overlap with the slots on either
side yourself.

### Picking a slot for new templates

| Minute | Use |
|---|---|
| `:00` | Weather's. One more template at most. |
| `:30` | Calendar's. One more **daily** template is fine, but not a second that runs all day. |
| `:15`, `:45` | One template at a time. Taken: `:15` at 07, 09, 11, 12, 15 and 16; `:45` at 10, 11, 12 and 20. |
| `:55` | Brief personal content that needs a clear moment before the hour |
| `*/N` | Real-time data only. `timeout` must be 120 s or less when N is under 15. Add a `refresh_interval`. |

For an hourly or daily template, use `:00` or `:30`, whichever has more room.
Otherwise use a free `:15` or `:45`, and check that the hold before it has ended.

### Pairing `timeout` with `hold`

`timeout` has to outlast whatever shows first:

- A priority 5 template at `:00` waits behind weather (600 s), so it needs a
  `timeout` above 600.
- A lower priority one may wait behind several. `1800` is a safe minimum for
  hourly content.
- 600 s or less only suits urgent content, such as BART, where late is worse than
  never.

### Webhook conventions

Webhooks can arrive at any time, and queue by priority like everything else.
These options are set in the integration's code.

**`interrupt=True`** shows the message right away, by ending the current one if
its priority is below 8. It ignores `min_hold`, and works whatever the new
message's own priority is. Use it for changes that need to be seen at once, such
as Plex play and pause.

**`interrupt=False`** (the default) leaves it to priority. Use it for
notifications, such as friend messages.

**`supersede_tag`** marks messages about the same thing. A new one removes
waiting messages with the same tag. With an interrupt, it also ends the current
one if it has that tag, even at priority 8 or higher.

**`indefinite=True`** marks a message that usually ends with another event.
If the event never arrives, the scheduler logs the timeout and releases the
board after `hold` seconds. Each new Plex play, resume or pause starts a fresh
hold of up to four hours by default.

**Plex and friend messages.** Both are priority 8, so a friend message waits
while Plex plays, and shows when playback pauses or stops. After 600 s it's
dropped. This is on purpose, to leave playback alone. Below priority 8, a friend
message replaces what's showing after `min_hold`.

**Quiet mode.** Everything keeps running, but messages are kept instead of sent.
When the board wakes, it shows the latest one. See
[`scheduler`](contrib/scheduler.md).

**Vestaboard's own quiet hours.** The board refuses messages during these. The
app retries every 60 seconds until the message times out, and treats the board as
idle. So:

- waiting messages show in priority order afterwards, if they haven't timed out
- Plex pause and stop events are ignored, so the board may be out of date until
  the next event

Use quiet mode instead if you can: turn off Vestaboard's quiet hours, and switch
quiet mode with iOS Shortcuts tied to your sleep schedule.

## Contrib integrations

| File | Description |
|---|---|
| [`bart.json`](contrib/bart.md) | BART real-time departure board |
| [`birthdays.json`](contrib/birthdays.md) | Upcoming birthdays from iCloud Contacts; prominent self-birthday display |
| [`calendar.json`](contrib/calendar.md) | Today's calendar events (ICS and iCloud CalDAV) |
| [`discogs.json`](contrib/discogs.md) | Daily vinyl suggestion from your Discogs collection |
| [`diving.json`](contrib/diving.md) | Scuba diving conditions via NOAA NDBC buoy data or Open-Meteo, and days since your last dive |
| [`message.json`](contrib/message.md) | Friend messages via iOS Shortcuts → webhook |
| [`morning_night.json`](contrib/morning_night.md) | Good morning and good night messages with moon phase visual |
| [`notion.json`](contrib/notion.md) | Notion automation notifications via webhook |
| [`parcel.json`](contrib/parcel.md) | Upcoming package delivery from Parcel |
| [`plex.json`](contrib/plex.md) | Plex Media Server now-playing via webhook |
| [`qbittorrent.json`](contrib/qbittorrent.md) | Seeding stats from qBittorrent Web UI |
| (no JSON) [`scheduler`](contrib/scheduler.md) | Switch quiet and public mode by webhook |
| [`trakt.json`](contrib/trakt.md) | Trakt.tv upcoming calendar, next up and now-playing |
| [`unraid.json`](contrib/unraid.md) | Unraid server status — array capacity and uptime |
| [`uptimerobot.json`](contrib/uptimerobot.md) | Service outage alerts from UptimeRobot (API polling) |
| [`weather.json`](contrib/weather.md) | Current weather conditions via Open-Meteo |
| [`ynab.json`](contrib/ynab.md) | Net worth tracker from YNAB (You Need A Budget) |
| [`youtube.json`](contrib/youtube.md) | Live streams from YouTube subscriptions |
