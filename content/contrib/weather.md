# weather.json

Current weather and today's high and low for your city, every hour. No account or
API key needed.

```
[Y] CLEAR
SAN FRANCISCO
62F H:68 L:54
```

## Configuration

Add `weather` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[weather]
city = "San Francisco"
```

| Key | Required | Description |
|---|---|---|
| `city` | Yes | City name, optionally with a two-letter country code: `"Paris, FR"` |
| `units` | No | `"imperial"` (°F, mph, default) or `"metric"` (°C, km/h) |

A US state (`"Portland, OR"`) only limits the search to the US; it doesn't pick
the state. `"Portland, ME"` gives you Portland, Oregon. If the board shows the
wrong place's weather, use a larger city nearby with a unique name.

## Display

The city name comes from the weather service, so small differences in how you
typed it don't matter. If the service can't be reached, the last forecast is used
for up to 4 hours.

Your own templates can also use `{feels_like}`, `{wind}` and `{precip}` (chance
of rain) from this integration. See
[integration templates](../README.md#integration-templates).

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `conditions` | Hourly (`0 * * * *`) | 600 s | 1800 s | 5 | Shown |

Change any of these with a
[schedule override](../README.md#schedule-overrides).

Weather is the main content at the top of each hour. Check the
[schedule map](../README.md#schedule-map) before adding something else there.

## Keeping data current

Data comes from [Open-Meteo](https://open-meteo.com/en/docs), which is free for
non-commercial use. If it changes, update `integrations/weather.py`:

- `_GEOCODING_URL` and `_FORECAST_URL` for the endpoints
- `_WMO_CONDITIONS` for [weather codes](https://open-meteo.com/en/docs#weathervariables).
  An unknown code shows as `UNKNOWN`.
