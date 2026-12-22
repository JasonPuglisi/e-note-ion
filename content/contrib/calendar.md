# calendar.json

What's left on today's calendar, every hour. Reads public or secret `.ics` links,
private iCloud calendars, or both.

```
TODAY
[B] 30M STANDUP
[G] RENT DUE
```

Calendar events can also turn other templates on and off; see
[calendar-driven gating](../../README.md#calendar-driven-gating).

## Configuration

Add `calendar` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add one or
both of the setups below to `config.toml`, and restart.

### Calendar links (Google, iCloud public, others)

```toml
[calendar]
urls = ["https://calendar.google.com/calendar/ical/.../basic.ics"]
# colors = ["B"]
```

| Key | Required | Description |
|---|---|---|
| `urls` | Yes | One or more `https://` links to `.ics` feeds |
| `colors` | No | One color letter per URL, in the same order: `R` `O` `Y` `G` `B` `V` `W` `K` |

- **Google:** on a computer, open **Settings**, pick the calendar under
  **Settings for my calendars**, then **Integrate calendar** → **Secret address
  in iCal format**
  ([Google's steps](https://support.google.com/calendar/answer/37648)). If it's
  missing on a work or school account, your admin may have turned sharing off.
- **iCloud:** in Calendar on iPhone, tap the info button beside the calendar,
  turn on **Public Calendar**, then use **Share Link** to copy it
  ([Apple's steps](https://support.apple.com/guide/iphone/share-icloud-calendars-iph7613c4fb/ios)).
  Replace `webcal://` with `https://`.

Anyone with one of these links can read the calendar, so treat it like a
password.

iCloud links carry the calendar's color. Google's don't: set `colors`, or events
show without a square.

### Private iCloud calendars (CalDAV)

```toml
[calendar]
caldav_url = "https://caldav.icloud.com/"
username = "you@icloud.com"
password = "xxxx-xxxx-xxxx-xxxx"
# calendar_names = ["Work", "Personal"]
```

| Key | Required | Description |
|---|---|---|
| `caldav_url` | Yes | `https://caldav.icloud.com/` |
| `username` | Yes | Apple Account email address |
| `password` | Yes | App-specific password, not your Apple Account password. Create one at https://account.apple.com → **Sign-In and Security** → **App-Specific Passwords** (needs two-factor authentication) |
| `calendar_names` | No | Calendars to include. Default: all. The order breaks ties between events that start together |

Colors come from the calendars themselves. Google Calendar can't be used this
way because it requires OAuth; use its secret link instead.

To use both setups, put all the keys in one `[calendar]` section. When events
start together, those from links come first.

## Display

Timed events come first, soonest at the top, then all-day events alphabetically.
Each gets one row, and `...` marks a title that was cut. A Note fits 2 events and
a Flagship 5. Events that have ended, are cancelled or have no title are left
out, and the template is skipped when nothing is left today.

| Prefix | Meaning |
|---|---|
| `NOW` | In progress, or starting within 2.5 minutes |
| `30M` | Minutes until it starts, to the nearest 5 |
| `2H` | Hours until it starts, to the nearest hour (from 57.5 minutes) |
| none | All-day event |

The square is the board color closest in hue to the calendar's color.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `today` | Hourly at :30 (`30 * * * *`) | 300 s | 1800 s | 5 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides).

## Keeping data current

- **Calendar links** are cached for 30 minutes. If you reset a Google secret
  address or re-share an iCloud calendar, update `urls`.
- **iCloud calendars** are listed once at startup. Restart after adding,
  renaming or recoloring one.
- Changing your Apple Account password
  [revokes every app-specific password](https://support.apple.com/en-us/102654).
  Create a new one and update `config.toml`.
