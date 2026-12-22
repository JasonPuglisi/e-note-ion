# Migrations

What to change when you move to a new major version, newest first. Minor and
patch releases never need anything.

## 1.x → 2.0

2.0 renames some `config.toml` keys, and drops the code that converted two older
formats for you. Everything here is a one-time edit to `config.toml`. Check each
section below: you may not need them all.

Content JSON, CLI flags, webhooks, `GET /state` and every other key are
unchanged.

### Friend message credentials moved

**Do this one before you upgrade,** or your friends' messages stop working.

Rename each `[webhook.credentials.<name>]` section that has
`webhooks = ["message"]`:

| Old | New |
|---|---|
| `[webhook.credentials.message-admin]` | `[webhook.credentials.message.admin]` |
| `[webhook.credentials.alice]` | `[webhook.credentials.message.friend.alice]` |

Keep `secret_hash`. The `webhooks` line is no longer needed. Registering your
friends again also works. Credentials for everything else, such as `plex` and
`notion`, stay as they are.

**If you miss it:** nothing shows at startup. The old sections are ignored, a new
admin secret is generated, and messages get a `401`.

### Discogs and TMDb keys renamed

Every integration now calls its key `api_key`. The values stay the same.

| Section | Old key | New key |
|---|---|---|
| `[discogs]` | `token` | `api_key` |
| `[tmdb]` | `api_read_access_token` | `api_key` |

**If you miss it:**

- **Discogs** fails with `Missing required config key [discogs].api_key in
  config.toml`, which also shows on `/health`.
- **TMDb** is optional, so it turns off without an error. Plex and Trakt go back
  to their own titles and episode numbers, which is easy to miss.

The integration tests still use `DISCOGS_TOKEN` and `TMDB_API_READ_ACCESS_TOKEN`.

### Trakt and Google sign-ins moved

The three values the app saves for itself now have their own section:

```toml
[trakt]
client_id = "..."        # yours, unchanged
client_secret = "..."    # yours, unchanged
calendar_days = 7        # yours, unchanged

[trakt.auth]             # written by the app: don't edit
access_token = "..."
refresh_token = "..."
expires_at = 1234567890
```

Move `access_token`, `refresh_token` and `expires_at` into `[trakt.auth]`, and
the same for `[google]` and `[google.auth]`.

**Put the `.auth` section after your own keys.** In TOML, everything below a
header belongs to it, so a `[trakt]` key placed under `[trakt.auth]` is no longer
read.

You can also delete the three values and sign in again.

**If you miss it:** the app asks you to sign in again, with a new code in the
log. Nothing is lost.

### `[scheduler.quiet]` is now one key

Replace this:

```toml
[scheduler.quiet]
active = true
```

with `quiet = true` (or `false`) under `[scheduler]`.

**If you miss it:** the app doesn't start, and says
`Error: [scheduler] quiet must be true or false in config.toml, found {'active': True}.`
