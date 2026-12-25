# plex.json

What's playing on your Plex Media Server, sent to the board by webhook.

```
[G] NOW PLAYING
THE BEAR
S3E3 DOORS
```

## Requirements

- Plex Pass on the server owner's account. Webhooks are a
  [Plex Pass feature](https://support.plex.tv/articles/115002267687-webhooks/).
- A Plex server that can reach e-note-ion. Your local network is enough.

## Configuration

### 1. Turn on the webhook

Add this to `config.toml` and restart:

```toml
[webhook]
bind = "0.0.0.0"  # accept connections from other machines and from Docker
```

Copy the secret from the log. The first start prints it once, after `Webhook
credential auto-generated for 'plex'`. To get a new one, delete
`[webhook.credentials.plex]` and restart.

It doesn't need to be in `content_enabled`.

### 2. Add it to Plex

In Plex Web, open your account settings → **Webhooks** → **Add Webhook** and
enter:

```
http://<host-ip>:<port>/webhook/plex?secret=<your-secret>
```

The port is `8080` unless you mapped it to another one. The Unraid template maps
it to `32800`.

Plex can't send custom headers, so the secret goes in the URL. To keep it out of
the URL, have a reverse proxy add it and point Plex at the proxy:

```nginx
location /webhook/plex {
    proxy_pass http://127.0.0.1:32800/webhook/plex;
    proxy_set_header X-Webhook-Secret "your-secret";
}
```

### 3. Optional: better titles

Set up [TMDb](trakt.md#tmdb-titles-and-episode-numbers) for standard titles and
season numbers, mostly useful for anime.

## Display

The square shows the state. The text is `NOW PLAYING` for all three.

| Square | State | Stays up |
|---|---|---|
| `[G]` green | Playing or resumed | Until the next Plex event or 4 hours |
| `[Y]` yellow | Paused | Until the next Plex event or 4 hours |
| `[R]` red | Stopped | 60 seconds |

- **Episodes:** show on row 2, then season, episode and title. If the line is too
  long, a leading "The", "A" or "An" is dropped before it's cut with `...`.
- **Movies:** the title uses rows 2 and 3.
- Music, photos and trailers are ignored.

Changes take 3 seconds to appear, so skipping between episodes doesn't flash the
board.

Webhooks cover the server owner and everyone the server is shared with. The board
can show any of it, not just what you watch.

**One player at a time.** The first player to start keeps the board until it
stops, or until its card reaches its hold limit. Other players are ignored until
then. One that's already playing appears the next time it plays or resumes.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `now_playing` | On play or resume | Up to 4 hours | 30 s | 8 | Hidden |
| `paused` | On pause | Up to 4 hours | 30 s | 8 | Hidden |
| `stopped` | On stop | 60 s | 30 s | 8 | Hidden |

`timeout`, `priority` and `private` can be changed with a
[schedule override](../README.md#schedule-overrides). Each template also accepts a `hold` override in seconds.

- **Plex holds the board until the next event or timeout**, including while paused. Messages from
  friends wait for the next pause or stop.
- **Each play, resume or pause starts a new hold.** If Plex misses the stop
  event, the scheduler logs when the hold expires and lets other content run.
- Playback replaces ordinary content right away, but waits for content at
  priority 8 or above, such as BART or an outage. If that takes more than 30
  seconds, the card is dropped, and pause and stop are ignored until the next
  play.

## Troubleshooting

- The endpoint answers `200 Discarded` even when it works, because the card is
  sent after the 3-second wait.
- **Pause and stop do nothing:** check whether the board's own quiet hours are
  on. The board refuses updates then, so nothing counts as playing. The
  [software quiet mode](scheduler.md) doesn't have this problem.

## Keeping data current

Plex doesn't publish a changelog for webhooks. After a major Plex update, check
that play, pause and stop still work, and compare the payload with
[Plex's webhook docs](https://support.plex.tv/articles/115002267687-webhooks/).
The integration uses `event` and, under `Metadata`, `type`, `title`,
`grandparentTitle`, `parentIndex`, `index` and `Guid`. It tells players apart by
`uuid` under `Player`.
