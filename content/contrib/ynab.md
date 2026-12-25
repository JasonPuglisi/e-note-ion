# ynab.json

Your net worth from YNAB and how it's changed, once a day.

```
[G] NET WORTH
$124.8K
+2.6%
```

## Configuration

Add `ynab` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[ynab]
api_key = "your-personal-access-token"
```

| Key | Required | Description |
|---|---|---|
| `api_key` | Yes | Personal access token. In YNAB, open **Account Settings** → **Developer Settings** → **New Token**. It's shown only once |
| `budget_id` | If you have more than one | Which budget (YNAB now calls it a plan) to use. It's in the web app's address: `app.ynab.com/<budget_id>/budget` |
| `period` | No | What to compare with: `"month"` (the same day last month, default), `"ytd"` (since January 1) or `"year"` (the same day last year) |

The token can read and change your YNAB data, so keep `config.toml` private.

## Display

- **Square:** green if net worth is the same or higher than at the start of the
  period, red if it's lower or below zero.
- **Amount:** the total of all open accounts, including tracking accounts and
  debts. Whole dollars under $10,000, then shortened: `$50.5K`, `$1.2M`. It
  always uses `$`, whatever your currency.
- **Change:** the total of all transactions since the start of the period, as a
  percentage of the absolute value of your net worth then. If you started at zero,
  the card shows `+$0` or `-$0` according to the direction of the change. Longer
  periods are labeled: `+8.1% YTD` or `+8.1% 1Y`.

If YNAB can't be reached, the last result is used for up to 24 hours.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `net_worth` | Daily at 11:15 (`15 11 * * *`) | 300 s | 3600 s | 3 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Results are cached for 30
minutes. YNAB allows 200 requests an hour, and each run uses two or three.

## Keeping data current

The integration uses [YNAB's plans API](https://api.ynab.com/). Your existing
`budget_id` setting still selects the same plan.
