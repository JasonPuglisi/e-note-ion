# discogs.json

A random record from your Discogs collection to play each morning.

```
[B] MORNING SPIN
KIND OF BLUE
MILES DAVIS
```

## Configuration

Add `discogs` to `[scheduler].content_enabled`
([how the filter works](../README.md#content-filter-content_enabled)), add this
to `config.toml`, and restart:

```toml
[discogs]
api_key = "your-discogs-personal-access-token"
```

| Key | Required | Description |
|---|---|---|
| `api_key` | Yes | Personal access token from https://www.discogs.com/settings/developers |
| `folder_id` | No | Collection folder to pick from. Default: `0`, the whole collection |

Your username is looked up from the token.

## Display

- The square is the cover art's main color. It's yellow when there's no usable
  cover, and white when the cover is mostly black.
- Only the first artist is shown, under the name credited on that release.
- A leading "The" is dropped from the album and artist.

Every record is equally likely each day, so repeats happen.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `morning_spin` | Daily at 08:30 (`30 8 * * *`) | 600 s | 3600 s | 5 | Shown |

Change any of these with a
[schedule override](../README.md#schedule-overrides). It shares 08:30 with
`calendar`, and the long timeout lets either one go first.

## Keeping data current

The API is documented at https://www.discogs.com/developers/. The integration
uses `/oauth/identity` and
`/users/{username}/collection/folders/{folder_id}/releases`. If either changes,
update `integrations/discogs.py`.
