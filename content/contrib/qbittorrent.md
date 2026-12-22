# qbittorrent.json

How many torrents qBittorrent is seeding and their total size, once a day.

```
[B] TORRENTS
4 SEEDING
1.2 TB
```

## Requirements

qBittorrent with its Web UI turned on, reachable from e-note-ion over your local
network. If e-note-ion runs in Docker, the container needs access to that network
too.

**Don't expose the Web UI to the internet.** Over `http://`, your username and
password are sent unencrypted.

## Configuration

Add `qbittorrent` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[qbittorrent]
url = "http://192.168.1.50:8080"
username = "admin"
password = "your-password"
```

| Key | Required | Description |
|---|---|---|
| `url` | Yes | Web UI address, by local IP or hostname |
| `username` | Yes | Web UI username |
| `password` | Yes | Web UI password |
| `verify_tls` | No | Set to `false` for a self-signed certificate. Default: `true` |

## Display

The size is the content being seeded, not the amount uploaded. It's shown in TB
from 1 TB up and GB below that, counting 1 TB as 1024 GB. The template is skipped
when nothing is seeding.

If qBittorrent can't be reached, the last result is shown again, however old it
is.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `status` | Daily at 10:45 (`45 10 * * *`) | 300 s | 3600 s | 3 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Results are cached for 30
minutes.

## Keeping data current

Works with qBittorrent before and after 5.2, which changed the login response and
cookie name. The integration uses `POST /api/v2/auth/login` and
`GET /api/v2/torrents/info?filter=seeding`. Check them after a major release:
[Web API docs](<https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-5.0)>).
