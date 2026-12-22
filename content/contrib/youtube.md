# youtube.json

A live stream from one of your YouTube subscriptions, checked twice a day.

```
[R] STREAMING
LOFI GIRL
LOFI HIP HOP...
```

## Configuration

### 1. Create Google credentials

In the [Google Cloud Console](https://console.cloud.google.com/):

1. Create a project and enable the **YouTube Data API v3**.
2. Set up the OAuth consent screen, with yourself as a user.
3. Create an OAuth client of type **TVs and Limited Input devices**
   ([Google's steps](https://developers.google.com/identity/protocols/oauth2/limited-input-device)).
4. Set the publishing status to **In production**. In **Testing**, Google signs
   you out [every 7 days](https://support.google.com/cloud/answer/15549945).
   Personal use doesn't need Google's verification, but you'll see an "unverified
   app" warning when you sign in.

### 2. Add them to the config

Add `youtube` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart. The section is `[google]` so other Google
integrations can share it:

```toml
[google]
client_id = "your-google-oauth-client-id"
client_secret = "your-google-oauth-client-secret"
```

| Key | Required | Description |
|---|---|---|
| `client_id` | Yes | From your OAuth client |
| `client_secret` | Yes | From your OAuth client |

`config.toml` must be writable, because the sign-in is saved there.

### 3. Sign in

Look for this in the [container logs](../../README.md#quick-start-with-docker):

```
Google auth required. Go to <url> and enter: <code>
```

Open the URL on any device, sign in, and enter the code. If it expires, restart
to get a new one. e-note-ion asks only for read access to your YouTube account.

The sign-in is saved under `[google.auth]` and renewed by itself. Don't edit that
section, and keep it below your other `[google]` settings: anything under its
header becomes part of it.

## Display

If several channels are live, the most recently started stream is shown. A
leading "The", "A" or "An" is dropped from the channel and title. The template is
skipped when nobody is live.

Only streams in a channel's public feed of recent videos are found.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `live` | Daily at 12:45 and 20:45 (`45 12,20 * * *`) | 300 s | 3600 s | 4 | Hidden |

Change any of these with a
[schedule override](../README.md#schedule-overrides).

Each run uses about 1 unit of YouTube's 10,000-unit daily quota per 50
subscriptions, plus 1 per 50 recent videos: roughly 30 units for 100 channels.
Subscriptions are cached for 6 hours, so a new one can take that long to count.

## Keeping data current

If signing in breaks, delete the `[google.auth]` section and restart to sign in
again. If the log asks you to sign in but shows no new code, restart.

Quota use is in the Google Cloud Console under the YouTube Data API v3.
