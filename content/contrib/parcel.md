# parcel.json

Your next delivery from [Parcel](https://parcel.app/), twice a day.

```
[V] ON THE WAY
NEW HEADPHONES
TOMORROW
```

## Requirements

Parcel Premium, $9.99 per year.

## Configuration

Add `parcel` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[parcel]
api_key = "your-parcel-api-key"
```

| Key | Required | Description |
|---|---|---|
| `api_key` | Yes | Generate one at https://web.parcelapp.net |

## Display

The delivery with the earliest expected date is shown. Ties go alphabetically by
name, and deliveries without a date come last. The template is skipped when
nothing is active.

Row 1 is `ON THE WAY` for every active delivery, including ones waiting for
pickup or not yet with the carrier. The square is the carrier:

| Carrier | Color |
|---|---|
| USPS | `[B]` blue |
| UPS | `[O]` orange |
| FedEx | `[V]` violet |
| DHL | `[Y]` yellow |
| Amazon (`amzl…` codes) | `[B]` blue |
| OnTrac (`laser` code) | `[B]` blue |
| All others | `[O]` orange |

Row 3 is when to expect it:

| Shown | Meaning |
|---|---|
| `DELIVERING` | Out for delivery |
| `TODAY` | Expected today, or overdue |
| `TOMORROW`, `IN N DAYS` | Expected later |
| blank | No expected date |

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `deliveries` | Daily at 09:15 and 15:15 (`15 9,15 * * *`) | 600 s | 1800 s | 5 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Parcel allows 20 requests
an hour. Results are cached for 30 minutes, so checking more often doesn't help.

If Parcel can't be reached, the last result is shown again, however old it is.

## Keeping data current

- **Carriers:** colors are set in `_CARRIER_COLORS` in `integrations/parcel.py`,
  using codes from https://api.parcel.app/external/supported_carriers.json.
- **API:** https://parcel.app/help/api-view-deliveries.html. The integration
  calls `/external/deliveries/?filter_mode=active` and treats status codes 2 (in
  transit), 3 (awaiting pickup), 4 (out for delivery) and 8 (info received) as
  active.
