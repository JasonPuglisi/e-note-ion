# E•NOTE•ION

![E•NOTE•ION](https://raw.githubusercontent.com/JasonPuglisi/e-note-ion/main/assets/social-preview.png)

[![CI](https://github.com/JasonPuglisi/e-note-ion/actions/workflows/ci.yml/badge.svg)](https://github.com/JasonPuglisi/e-note-ion/actions/workflows/ci.yml)

A self-hosted content scheduler for Vestaboard split-flap displays: the
[Note](https://www.vestaboard.com/note) (3×15) and the Flagship (6×22).

You write messages as JSON files with cron schedules and priorities, or turn on
the bundled ones: weather, calendars, transit, now playing, and
[more](https://github.com/JasonPuglisi/e-note-ion/blob/main/content/README.md#contrib-integrations). There's no web UI, database,
or extra cloud service, just files and one Python process.

> This project is primarily agent-developed using [Claude](https://claude.ai),
> with human design, decision-making, guidance, and review. See
> [Philosophy](#philosophy).

It suits people who want to run their board like infrastructure. If you'd rather
have a web UI and drag-and-drop scheduling, try
[FiestaBoard](https://github.com/Fiestaboard/FiestaBoard). There are more
[alternatives](#alternatives) below.

## Quick start with Docker

**1. Get a Vestaboard API token.** Create one in the API tab at
[web.vestaboard.com](https://web.vestaboard.com), or in the mobile app under
Settings → Advanced Settings. Allow both **Read** and **Write**. It's shown only
once.

**2. Create `config.toml`:**

```toml
[scheduler]
# model = "flagship"                # uncomment for a 6×22 board
timezone = "America/Los_Angeles"    # the container uses UTC without this
content_enabled = ["weather"]

[vestaboard]
api_key = "your-vestaboard-api-token"

[weather]
city = "San Francisco"
```

This file holds your secrets, so never commit it. The app also writes to it, to
save sign-ins and mode changes. On Linux, let the container's user (`nobody`,
65534) do that:

```bash
sudo chgrp 65534 config.toml && chmod 660 config.toml
```

**3. Run it:**

```bash
docker run -d \
  --name e-note-ion \
  --restart unless-stopped \
  -v "$PWD/config.toml:/app/config.toml" \
  -v e-note-ion-data:/app/data \
  ghcr.io/jasonpuglisi/e-note-ion:latest
```

Don't mount `config.toml` read-only (`:ro`).

**4. Check the log** with `docker logs -f e-note-ion`. It shows what's on the
board now, then each schedule it loaded. The weather appears at the top of the
next hour.

Images are built for `linux/amd64` and `linux/arm64`. To stay on one major
version, use a tag such as `:2` instead of `:latest`.

## Next steps

- **Turn on more content.** Add names to `content_enabled` and fill in their
  settings. [Contrib integrations](https://github.com/JasonPuglisi/e-note-ion/blob/main/content/README.md#contrib-integrations)
  lists them, each with a setup guide.
  [`config.example.toml`](https://github.com/JasonPuglisi/e-note-ion/blob/main/config.example.toml) has every setting.
- **Write your own.** Put JSON files in a folder and mount it with
  `-v /path/to/your/content:/app/content/user`. The format is in
  [`content/README.md`](https://github.com/JasonPuglisi/e-note-ion/blob/main/content/README.md).
- **Receive webhooks,** for Plex, friend messages, Notion, and quiet mode from
  your phone. See [Webhooks](https://github.com/JasonPuglisi/e-note-ion/blob/main/docs/webhook-reverse-proxy.md).
- **Hear about problems.** See [Health](https://github.com/JasonPuglisi/e-note-ion/blob/main/docs/health-alerts.md).
- **Use Apple Home** switches for quiet and public mode. See
  [Homebridge](https://github.com/JasonPuglisi/e-note-ion/blob/main/docs/homebridge.md).

Restart the container after changing the config or content.

### Integrations that need you to sign in

Trakt and YouTube print a short code and a web address to the log. Open the
address on any device, enter the code and approve access. The app saves the
sign-in to `config.toml`.

Until then, their templates are skipped with a warning, `/health` counts them as
errors, and everything else runs normally.

## Settings

These go under `[scheduler]`:

| Key | Default | Description |
|---|---|---|
| `model` | `"note"` | `"note"` (3×15) or `"flagship"` (6×22) |
| `content_enabled` | _(absent)_ | Which content files run on a schedule, by name without `.json`. Absent: all of `user/`, none of `contrib/`. `["*"]`: everything. `["bart", "my_quotes"]`: only those, from either folder. `[]`: nothing. Webhooks work whatever this says. |
| `timezone` | system timezone | [IANA name](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones) for schedules and displayed times, such as `"America/Los_Angeles"` |
| `public` | `false` | Hide templates marked `private`, for when guests can see the board |
| `quiet` | `false` | Stop updating the board, and keep the latest message ready for when it wakes |
| `min_hold` | `60` | Seconds every message stays up before a queued one with priority 8 or higher can replace it. `0` turns this off, which isn't recommended: the flaps need time to settle. |
| `log_level` | `"INFO"` | `"DEBUG"`, `"INFO"`, `"WARNING"`, `"ERROR"` or `"CRITICAL"`. `"DEBUG"` adds cache hits, retries and state changes. |

You can switch `public` and `quiet` while the app is running, from
[webhooks](https://github.com/JasonPuglisi/e-note-ion/blob/main/content/contrib/scheduler.md) or
[Apple Home](https://github.com/JasonPuglisi/e-note-ion/blob/main/docs/homebridge.md). The app saves the change here.

Calendar events can also turn templates on and off, such as showing BART only on
days you commute. See `[scheduler.calendar_schedule]` in
[`config.example.toml`](https://github.com/JasonPuglisi/e-note-ion/blob/main/config.example.toml).

## Upgrading

```bash
docker pull ghcr.io/jasonpuglisi/e-note-ion:latest
docker rm -f e-note-ion
```

Then run the `docker run` command again. Your config and the `e-note-ion-data`
volume are kept. Without that volume, each new container starts with an empty
health history.

Before moving to a new major version, follow [MIGRATIONS.md](https://github.com/JasonPuglisi/e-note-ion/blob/main/MIGRATIONS.md).

## Other ways to run it

### Unraid

Use the template in
[unraid-templates](https://github.com/JasonPuglisi/unraid-templates). It has
fields for the config file, your content folder, the data folder, timezone and
webhook port. Create the config file first.

For the log, open the **Docker** tab, click the e-note-ion icon, then **Logs**.

### PyPI

Needs Python 3.14 or later.

```bash
pip install e-note-ion
e-note-ion --config /path/to/config.toml    # default: ./config.toml
```

The wheel includes the bundled templates. Enable them with `content_enabled`
as in Docker. Your own files still go in `content/user/` under the directory
where you start the scheduler. If you already keep a `content/contrib/` directory
there, it takes precedence for scheduled content. Plex, Notion and friend
message webhooks use the templates shipped with the package.

### From source

Needs Python 3.14 or later and [uv](https://github.com/astral-sh/uv).

```bash
git clone https://github.com/JasonPuglisi/e-note-ion.git
cd e-note-ion
uv sync
cp config.example.toml config.toml    # then fill it in
uv run e-note-ion
```

Your own content goes in `content/user/`, which Git ignores.

## Alternatives

| Project | What it does well |
|---|---|
| [FiestaBoard](https://github.com/Fiestaboard/FiestaBoard) | Full-featured self-hosted app with a web UI and rich scheduling |
| [Vestaboard+](https://www.vestaboard.com/plus) | Vestaboard's own subscription, with ready-made channels and [Zapier](https://www.vestaboard.com/help/zapier) and [IFTTT](https://www.vestaboard.com/help/ifttt) connections |
| [jparise/vesta](https://github.com/jparise/vesta) | Clean Python library for the Vestaboard API, for building your own tools |
| [natekspencer/ha-vestaboard](https://github.com/natekspencer/ha-vestaboard) | Home Assistant integration for updating the board from automations |
| MCP servers | Emerging tools for updating the board from Claude and other agents |

## Philosophy

**Content as code.** Messages live in JSON files next to your other configs:
versioned, diffable, and deployed the same way as everything else. There's no
database to back up, no UI state to sync, and no vendor lock-in.

**An AI development experiment.** Claude writes most of the code. A human sets
direction, reviews plans, and makes the architectural calls. The goal isn't to
remove the human. It's to see how far thoughtful collaboration can go on a real
project with real constraints.

## Development

See [CONTRIBUTING.md](https://github.com/JasonPuglisi/e-note-ion/blob/main/CONTRIBUTING.md).

### Integration tests

These call the real APIs, so a plain `pytest` skips them:

```bash
cp .env.example .env    # then add your keys, without quotes
uv run pytest -m integration -v
```

Fill in the keys for the integrations you're testing, and add `-k <name>` to run
just those. If a test is skipped for a missing key, the run exits with code 5.
`.env` is git-ignored: never commit it.

| Key | Where to get it |
|---|---|
| `VESTABOARD_VIRTUAL_API_KEY` | [web.vestaboard.com](https://web.vestaboard.com) → Developer → Virtual Boards |
| `CALENDAR_URL` | Google/iCloud: secret-address `.ics` URL (see `content/contrib/calendar.md`) |
| `CALENDAR_CALDAV_URL` | `https://caldav.icloud.com/` for iCloud CalDAV |
| `CALENDAR_USERNAME` | Apple ID email address |
| `CALENDAR_PASSWORD` | App-specific password from [appleid.apple.com](https://appleid.apple.com) |
| `BART_API_KEY` | [api.bart.gov/api/register.aspx](https://api.bart.gov/api/register.aspx) |
| `DISCOGS_TOKEN` | [discogs.com/settings/developers](https://www.discogs.com/settings/developers) |
| `TRAKT_CLIENT_ID` | [trakt.tv/oauth/applications](https://trakt.tv/oauth/applications) → your app |
| `TRAKT_CLIENT_SECRET` | same app page |
| `TRAKT_ACCESS_TOKEN` | run Trakt auth flow once and copy from `config.toml` |
| `TMDB_API_READ_ACCESS_TOKEN` | [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api) (optional; enhances Plex/Trakt metadata) |
| `CALENDAR_CARDDAV_URL` | `https://contacts.icloud.com/` for iCloud birthday integration |
| `PARCEL_API_KEY` | [web.parcelapp.net](https://web.parcelapp.net) → API key (requires Parcel Premium) |
| `DIVING_NDBC_STATION` | [ndbc.noaa.gov](https://www.ndbc.noaa.gov/) station ID (e.g. `46221`) |
| `DIVING_LAT` | Station latitude |
| `DIVING_LON` | Station longitude |
| `YNAB_API_KEY` | [app.ynab.com/settings/developer](https://app.ynab.com/settings/developer) → Personal Access Token |
| `YNAB_BUDGET_ID` | Budget UUID from the YNAB web app URL (optional if you have one budget) |
| `UPTIMEROBOT_API_KEY` | [dashboard.uptimerobot.com/integrations](https://dashboard.uptimerobot.com/integrations) → Main API key |
| `GOOGLE_CLIENT_ID` | [console.cloud.google.com/apis/credentials](https://console.cloud.google.com/apis/credentials) → OAuth 2.0 Client ID (TV/limited input device) |
| `GOOGLE_CLIENT_SECRET` | Same OAuth client as above |
| `GOOGLE_REFRESH_TOKEN` | Run YouTube auth flow once and copy from `config.toml` (Production OAuth mode → no expiry; Testing → 7-day) |
