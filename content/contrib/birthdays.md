# birthdays.json

Birthdays from iCloud Contacts: a daily list of upcoming ones, and a greeting
that holds the board for an hour on your own.

```
❤️ BIRTHDAYS
TODAY ADAM S
FRI BRIANNA K
```

```
HAPPY BIRTHDAY
YOURNAME! ❤️
```

## Requirements

- An iCloud account whose contacts have birthdays filled in.
- For your own birthday: a "My Card" in iCloud Contacts with your birthday on it.
  This relies on an Apple extension, so other CardDAV servers can't show it.

Google isn't supported yet
([#393](https://github.com/JasonPuglisi/e-note-ion/issues/393)).

## Configuration

Add `birthdays` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart. The settings live in `[calendar]` and share a
login with [private iCloud calendars](calendar.md):

```toml
[calendar]
carddav_url = "https://contacts.icloud.com/"
username = "you@icloud.com"
password = "xxxx-xxxx-xxxx-xxxx"
```

| Key | Required | Description |
|---|---|---|
| `carddav_url` | Yes | `https://contacts.icloud.com/` |
| `username` | Yes | Apple Account email address |
| `password` | Yes | App-specific password, not your Apple Account password. Create one at https://account.apple.com → **Sign-In and Security** → **App-Specific Passwords** (needs two-factor authentication) |
| `birthdays_lookahead_days` | No | How many days ahead `today` looks. Default: `7` |

## Display

**`today`** lists one birthday per line: `TODAY` or a weekday, then the name.
Soonest first, then alphabetical. Names are a first name and last initial, or the
contact's nickname if iCloud sends one. It's skipped when nobody has a
birthday in the lookahead window. Your own birthday is left out.

**`self`** shows only on your birthday. If your name fills the row, the heart
wraps to row 3.

February 29 birthdays don't show in non-leap years.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `today` | Daily at 09:00 (`0 9 * * *`) | 600 s | 3600 s | 6 | Hidden |
| `self` | Daily at 08:00 (`0 8 * * *`) | 3600 s | 7200 s | 9 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides).

On your birthday, `self` keeps the board from 08:00 to 09:00. Other 08:00
content with a shorter timeout, such as the Trakt calendar, is dropped that day.

## Keeping data current

Contacts are cached for 24 hours, so a new or changed birthday can take a day to
appear. Restart to pick it up sooner.

Changing your Apple Account password
[revokes every app-specific password](https://support.apple.com/en-us/102654).
Create a new one and update `config.toml`.
