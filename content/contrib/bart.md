# bart.json

Live BART departures from one station toward one or two destinations, on weekday
mornings.

```
BART MILPITAS
[G] 08 14 31
[O] 03 18
```

## Configuration

Add `bart` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[bart]
api_key = "your-bart-api-key"
station = "MLPT"
line1_dest = "DALY"
# line2_dest = "BERY"
```

| Key | Required | Description |
|---|---|---|
| `api_key` | Yes | Free key from https://api.bart.gov/api/register.aspx |
| `station` | Yes | Station you leave from, e.g. `MLPT` for Milpitas |
| `line1_dest` | Yes | Where the first line's trains terminate, e.g. `DALY` for Daly City |
| `line2_dest` | No | Where the second line's trains terminate. Without it, row 3 is blank |

Use [station abbreviations](https://api.bart.gov/docs/overview/abbrev.aspx), not
names. Destinations are where the train ends its run, not where you get off.

## Display

- The square is the line's color, read from BART's API.
- Numbers are minutes until departure, always two digits. `00` is leaving now.
  Cancelled trains are omitted.
  As many as fit are shown.
- `NO SERVICE` means BART lists no departures for that destination. A wrong
  destination code looks the same.

If BART's API fails, the last departures stay up for at most 5 minutes.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `departures` | Every 5 minutes, 07:00–08:55 Mon–Fri (`*/5 7-8 * * mon-fri`) | 290 s | 60 s | 8 | Shown |

Departures refresh every 60 s while showing. Change any of these with a
[schedule override](../README.md#schedule-overrides).

BART takes over the board in this window. Lower-priority content shows only in
the gaps, for about a minute at a time, so it needs a long timeout to get a turn.
The 60 s timeout drops departures that would be stale by the time they showed.

## Keeping data current

Codes in `config.toml` need updating when BART opens a station or changes where a
line ends. Line colors update on restart.

- Station codes: https://api.bart.gov/docs/overview/abbrev.aspx
- Lines and where they end: https://www.bart.gov/schedules/pdfs
- Destinations currently served from a station (the `abbreviation` fields):
  `https://api.bart.gov/api/etd.aspx?cmd=etd&orig=MLPT&key=<key>&json=y`
