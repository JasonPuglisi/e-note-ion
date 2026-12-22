# ynab.json

Your net worth from YNAB and how it changed over the past month, once a day.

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

The token can read and change your YNAB data, so keep `config.toml` private.

## Display

- **Square:** green if net worth is the same or higher than a month ago, red if
  it's lower or below zero.
- **Amount:** the total of all open accounts, including tracking accounts and
  debts. Whole dollars under $10,000, then shortened: `$50.5K`, `$1.2M`. It
  always uses `$`, whatever your currency.
- **Change:** the total of all transactions since the same day last month, as a
  percentage. It's `+$0` if net worth was zero then, and has the wrong sign if it
  was below zero.

If YNAB can't be reached, the last result is shown again, however old it is.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `net_worth` | Daily at 11:15 (`15 11 * * *`) | 300 s | 3600 s | 3 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides). Results are cached for 30
minutes. YNAB allows 200 requests an hour, and each run uses two or three.

## Keeping data current

The integration uses the `/v1/budgets` endpoints. They still work, but
[YNAB's API docs](https://api.ynab.com/) now cover only `/v1/plans`. If requests
start failing, switch to those in `integrations/ynab.py`.
