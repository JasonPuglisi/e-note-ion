# diving.json

Dive conditions three times a day, and a daily count of days since your last
dive.

```
[G] WATER 58F
SWELL 3FT 12S
WIND 6KT NW
```

```
[B] SURFACED
12 DAYS AGO
```

## Configuration

Add `diving` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add a
location to `config.toml`, and restart:

```toml
[diving]
latitude = 36.6
longitude = -121.9
```

or a NOAA buoy, which measures conditions instead of modeling them:

```toml
[diving]
ndbc_station_id = "46014"
```

For each measurement the board uses the newest available buoy reading from
the past three hours. Wind and waves may be reported at different times.

| Key | Required | Description |
|---|---|---|
| `latitude`, `longitude` | Unless you set a buoy | Decimal coordinates for [Open-Meteo](https://open-meteo.com/en/docs/marine-weather-api). Its wave models are coarse (5–25 km), so coastal accuracy is limited |
| `ndbc_station_id` | Unless you set coordinates | Buoy ID from https://www.ndbc.noaa.gov/, e.g. `46014` (Point Arena, CA). Wins if both are set |
| `units` | No | `"imperial"` (ft, °F, default) or `"metric"` (m, °C) |
| `wind_units` | No | `"knots"` (default), `"mph"` or `"kmh"` |
| `last_dived_on` | No | Date of your last dive, `"YYYY-MM-DD"`. The webhook below writes it. A manual edit needs a restart |

## Logging a dive

`POST /webhook/diving` saves the date of your last dive. The count shows at the
next 10:00 run, not right away.

1. Turn on the webhook listener and restart:

   ```toml
   [webhook]
   bind = "0.0.0.0"  # accept connections from other devices and from Docker
   ```

2. Copy the secret from the log. The first start prints it once, after
   `Webhook credential auto-generated for 'diving'`. To get a new one, delete
   `[webhook.credentials.diving]` and restart.
3. Make the endpoint reachable from your phone. See
   [webhook TLS setup](../../docs/webhook-reverse-proxy.md).

Send the secret in an `X-Webhook-Secret` header with this body:

```json
{"dived_on": "2026-03-12"}
```

The response is `200 Discarded` whether or not the date was saved, because
nothing goes to the board. If the count doesn't change, look for `invalid
dived_on` in the log.

### iOS Shortcut

Import `content/contrib/shortcuts/Log Vestaboard Dive.shortcut` and enter your
webhook URL and secret. One tap then logs today's date. Its success message
appears even if the board rejected the date.

To build it yourself:

1. **Date**: Current Date.
2. **Format Date**: Custom, `yyyy-MM-dd`. Name the result `dived_on`.
3. **Text**: your webhook secret. Name the result `secret`.
4. **Get Contents of URL**: `https://<your-webhook-url>/webhook/diving`
   - Method: POST
   - Header: `X-Webhook-Secret` = `secret`
   - Body: JSON, with a Text key `dived_on` = `dived_on`
5. Optional: **Show Alert** with a confirmation. The prebuilt one picks a random
   line using **List** and **Get Item from List**.
6. To share it without your details, open **ⓘ** → **Import Questions** and add
   one for the URL and one for the secret text.

## Display

**`conditions`** shows water temperature, wave height and period, then wind speed
and direction. A missing reading shows as `--`.

The square is the worse of the two ratings below, and yellow if wave height or
wind is missing:

| Color | Wave height | Wind |
|---|---|---|
| Green | Up to 3 ft | Up to 12 kt |
| Yellow | Up to 5 ft | Up to 20 kt |
| Red | Over 5 ft | Over 20 kt |

Short, choppy waves make it one step worse: green becomes yellow, and yellow
becomes red. That happens when the period in seconds divided by the height in
feet is under 1.5, e.g. 3 ft waves every 4 seconds.

The limits come from common recreational practice: 3 ft is a comfortable maximum
for beginners, operators often cancel around 5 ft, and 20 kt is about where Small
Craft Advisories start.

**`last_dive`** shows `TODAY`, `1 DAY AGO` or `N DAYS AGO`, counted in
`[scheduler].timezone` (system time if unset). Until
a date is saved it's skipped, with a warning in the log each day; set
`disabled = true` for it if you don't want the count.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `conditions` | Daily at 07:15, 12:15 and 16:15 (`15 7,12,16 * * *`) | 600 s | 1800 s | 5 | Shown |
| `last_dive` | Daily at 10:00 (`0 10 * * *`) | 300 s | 3600 s | 3 | Hidden |

The integration checks for new data after an hour. If the source fails, it
can reuse the previous result for up to three hours. A buoy reading's age
counts from the observation, including any time spent in the cache.

Change any of these with a
[schedule override](../README.md#schedule-overrides).

## Keeping data current

NOAA adds and retires buoys. If yours stops reporting, pick another or switch to
coordinates:

- Station list: https://www.ndbc.noaa.gov/to_station.shtml
- One station: https://www.ndbc.noaa.gov/station_page.php?station=46014
- The file this reads: https://www.ndbc.noaa.gov/data/realtime2/46014.txt

If Open-Meteo renames a variable or endpoint, update `integrations/diving.py`
from its [marine](https://open-meteo.com/en/docs/marine-weather-api) and
[forecast](https://open-meteo.com/en/docs) docs.
