# unraid.json

Array usage and uptime of your Unraid server, once a day.

```
[O] UNRAID
14 / 20 TB
UP 3M 2D 8H
```

## Requirements

- Unraid 7.2 or later. Earlier versions don't have the API built in.
- e-note-ion on the same local network. If it runs in Docker, the container needs
  access to that network too.

**Don't expose the Unraid API to the internet.** It can control the server.

## Configuration

Add `unraid` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[unraid]
url = "http://192.168.1.10"
api_key = "your-unraid-api-key"
```

| Key | Required | Description |
|---|---|---|
| `url` | Yes | Server address, by local IP or hostname |
| `api_key` | Yes | Create one under **Settings** → **Management Access** → **API Keys**. The integration only reads, so give the key read-only access |
| `verify_tls` | No | Set to `false` for a self-signed certificate. Default: `true` |

## Display

- **Row 2** is used and total array space, in TB or GB (1 TB = 1000 GB, like the
  Unraid dashboard). Large sizes lose some spaces to fit a Note:
  `105.5/144.2 TB`. It's `[R] STOPPED` when the array is stopped and
  `[R] DEGRADED` when a data or parity disk is disabled, missing or in the wrong slot.
- **Row 3** is uptime in months, days and hours. A month counts as 30 days, and
  zeros are left out.

If the server can't be reached, the last result is used for up to 1 hour.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `status` | Daily at 11:45 (`45 11 * * *`) | 300 s | 3600 s | 3 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Results are cached for 30
minutes.

## Keeping data current

Unraid's API is still changing. After a major update, check that these fields
still exist: `info.os.uptime`, `array.state` and `array.capacity.kilobytes`.

- Docs: https://docs.unraid.net/API/
- Source: https://github.com/unraid/api
