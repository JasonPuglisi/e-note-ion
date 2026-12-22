# trakt.json

What you're watching now, the next episode to watch, and the next one to air,
from [Trakt](https://trakt.tv).

```
[V] NEXT AIRING
SEVERANCE
S2E5 FRI 21:00
```

```
[V] ON DECK
THE BEAR
S3E3 DOORS
```

```
[G] NOW PLAYING
THE BEAR
S3E3 DOORS
```

## Requirements

- A Trakt account. Free is enough, and your profile can be private.
- A writable `config.toml`: the sign-in is saved there. In Docker, don't mount it
  with `:ro`.

> **Trakt is changing sign-in.** To keep this working:
>
> - **January 1, 2027:** your Trakt app stops working unless you've linked a
>   GitHub account at https://developer.trakt.tv/apps.
> - **February 1, 2027:** signing in and renewing may fail, because e-note-ion
>   still uses the old address (`api.trakt.tv`).
>
> Details are in
> [Trakt's announcement](https://github.com/trakt/trakt-api/discussions/1031).

## Configuration

### 1. Create a Trakt app

1. Go to https://developer.trakt.tv/apps, link a GitHub account if asked, and
   create an app with any name.
2. If it asks for a redirect URI, use `urn:ietf:wg:oauth:2.0:oob`.
3. Copy the Client ID and Client Secret.

e-note-ion needs both. Trakt no longer gives apps a secret by default. If yours
has none, ask for one through **Request Production access**
([Trakt's docs](https://developer.trakt.tv/docs/create-an-app)).

### 2. Add it to the config

Add `trakt` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[trakt]
client_id = "your-trakt-client-id"
client_secret = "your-trakt-client-secret"
```

| Key | Required | Description |
|---|---|---|
| `client_id` | Yes | From your Trakt app |
| `client_secret` | Yes | From your Trakt app |
| `calendar_days` | No | How many days ahead to look for the next airing. Default: `7`, maximum: `33` |

### 3. Sign in

Look for this in the [container logs](../../README.md#viewing-container-logs):

```
Trakt auth required. Go to <url> and enter: <code>
```

Open the URL on any device and enter the code. It usually expires after 10
minutes; restart to get a new one. Until you've signed in, Trakt templates are
skipped and [health checks](../../README.md#health-monitoring) report an error.

e-note-ion saves the sign-in under `[trakt.auth]` and renews it by itself. Don't
edit that section, and keep it below your other `[trakt]` settings: anything
under its header becomes part of it.

If renewing fails, the log asks you to sign in again. If it doesn't show a new
code, restart.

## Display

**`calendar`** is the next episode to air from shows you've watched or
watchlisted, in your `[scheduler].timezone`.

**`next_up`** is the next unwatched episode of your most recently watched show.
It checks your last five shows and skips episodes that haven't aired.

**`watching`** is what Trakt says you're playing now. After you stop, the square
turns violet for one last card, on the second check that finds nothing playing.
It shows nothing at other times. A movie title uses rows 2 and 3.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `calendar` | Daily at 08:00 and 16:00 (`0 8,16 * * *`) | 1200 s | 1800 s | 4 | Hidden |
| `next_up` | Daily at 12:00 and 20:00 (`0 12,20 * * *`) | 1200 s | 1800 s | 4 | Hidden |
| `watching` | Every 3 minutes, 07:00–23:57 (`*/3 7-23 * * *`) | 180 s | 120 s | 7 | Hidden |

`watching` refreshes every 30 s while showing. `calendar` and `next_up` follow
weather, which shows first for 10 minutes.

Change any of these with a
[schedule override](../README.md#schedule-overrides), such as turning one off:

```toml
[trakt.schedules.calendar]
disabled = true
```

## TMDb titles and episode numbers

Trakt numbers many anime as one long season. With a free TMDb token, the Trakt
and Plex integrations use TMDb's titles and season numbers instead:

```toml
[tmdb]
api_key = "your-tmdb-api-read-access-token"
```

Copy the **API Read Access Token** (not the shorter API key) from
https://www.themoviedb.org/settings/api. Without it, both integrations use their
own titles and numbers.

## Keeping data current

- **Announcements:** Trakt posts API changes at
  https://github.com/trakt/trakt-api/discussions, and requires anyone with an API
  app to watch that repository.
- **API docs:** https://developer.trakt.tv. The old Apiary docs are deprecated.
- **Endpoints used:** `/calendars/my/shows/{date}/{days}`,
  `/users/me/watched/shows`, `/shows/{id}/progress/watched`,
  `/users/me/watching`, and `/oauth/device/code`, `/oauth/device/token` and
  `/oauth/token` for signing in.
- **Tokens:** access tokens last 7 days, and are renewed when less than a day is
  left. Each renewal replaces the refresh token, which is why `config.toml` must
  be writable.
