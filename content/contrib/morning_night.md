# morning_night.json

A good morning with today's weather as a picture, and a good night with the
current moon phase.

```
[K][K][O][O][O][K][K] GOOD
[K][O][Y][Y][Y][O][K] MORNING
[O][Y][Y][Y][Y][Y][O]
```

## Configuration

Add `morning_night` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)) and
restart. It has no settings of its own.

The morning picture uses the city from [`[weather]`](weather.md#configuration).
You don't need the weather template turned on, but without a city the picture is
always a sunrise.

## Display

**`good_morning`** is a 7×3 picture on the left:

| Weather | Picture |
|---|---|
| Clear, mostly clear, or unavailable | Orange and yellow sunrise |
| Partly cloudy | Sunrise with white clouds |
| Overcast, fog | White cloud |
| Drizzle, light rain or showers, freezing drizzle or rain | A few scattered blue squares |
| Rain, showers, heavy drizzle | More scattered blue squares |
| Snow | Scattered white squares |
| Thunderstorm | Scattered red squares |

Scattered pictures are different every day.

**`good_morning_september`** replaces it on September 21:

```
DO YOU REMEMBER
THE 21ST NIGHT
OF SEPTEMBER
```

**`good_night`** is a 5×3 moon in white and black. It's lit on the right while
waxing and on the left while waning, as seen from the northern hemisphere. A new
moon is all black.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `good_morning` | Daily at 07:00 (`0 7 * * *`), except September 21 | 300 s | 3600 s | 4 | Shown |
| `good_morning_september` | September 21 at 07:00 (`0 7 21 9 *`) | 300 s | 3600 s | 4 | Shown |
| `good_night` | Daily at 21:00 (`0 21 * * *`) | 300 s | 3600 s | 4 | Shown |

Weather goes first at both times, so these usually show about 10 minutes past the
hour.

Set the times to match when your board wakes and goes quiet, with a
[schedule override](../README.md#schedule-overrides). Move both mornings
together:

```toml
[morning_night.schedules.good_morning]
cron = "15 6 * * *"

[morning_night.schedules.good_morning_september]
cron = "15 6 21 9 *"

[morning_night.schedules.good_night]
cron = "30 21 * * *"
```

## Keeping data current

Nothing to maintain. The moon phase is calculated from a known new moon
(2000-01-06 18:14 UTC) and the average lunar month (29.53059 days).
