# Homebridge and Apple Home

Control the board's **Quiet** and **Public** modes from the Apple Home app, Siri,
Control Center and Home automations, through
[Homebridge](https://homebridge.io/).

- **Quiet** stops updating the board, and shows the latest message when it wakes.
- **Public** hides templates marked `private`.

To use iOS Shortcuts and Focus modes instead, see
[`scheduler.md`](../content/contrib/scheduler.md).

## Set it up

The companion plugin,
[`homebridge-e-note-ion`](https://github.com/JasonPuglisi/homebridge-e-note-ion),
puts both switches on one "Vestaboard" accessory. The Home app may still show two
tiles, but they stay grouped and move between rooms together.

1. [Turn on the webhook listener](webhook-reverse-proxy.md#turn-it-on), so that
   Homebridge can reach it.
2. Copy the `scheduler` and `state` secrets from e-note-ion's log.
3. In Homebridge, search for **e-note-ion**, install it, and fill in the
   listener's address and both secrets. The
   [plugin's README](https://github.com/JasonPuglisi/homebridge-e-note-ion#configuration)
   covers every setting.

The switches now work, and check for changes every 5 minutes by default.

### Instant updates (optional)

To update the switches as soon as a mode changes, have e-note-ion tell the
plugin:

1. Set `pushPort` in the plugin, such as `51828`, and restart Homebridge.
2. Copy the push secret from the Homebridge log. It's shown once.
3. Add this to e-note-ion's `config.toml` and restart it:

```toml
[homebridge]
url = "http://<homebridge-host>:51828/"
secret = "<push secret from the Homebridge log>"
```

The port has to match `pushPort`. The path doesn't matter. If the secret is
missing or wrong, the plugin answers `401` and ignores the update.

Keep the regular check on as a backup. If Homebridge can't be reached, the
failure is logged and the mode still changes.

### Networking

Homebridge is usually on the same network as e-note-ion, often on the same
machine, so plain HTTP is fine. If the traffic leaves your network, use
[HTTPS](webhook-reverse-proxy.md#do-you-need-https).

## Without the companion plugin

[`homebridge-http-webhooks`](https://www.npmjs.com/package/homebridge-http-webhooks)
can call the same endpoint. Define two switches whose on and off URLs `POST` to
`/webhook/scheduler`, with the secret as a header and the action as a JSON body.
Its README has the settings.

You get two separate accessories, and they only know about changes made in the
Home app. The plugin doesn't read `GET /state`, and can't use the `[homebridge]`
push: it expects the switch and its new state in the URL.

## API

Use these to build your own. Each needs its own secret, as an
`X-Webhook-Secret` header or `?secret=<secret>`.

### Change a mode

`POST /webhook/scheduler`, with the `scheduler` secret and one of these:

| Body | Effect |
|---|---|
| `{"action": "quiet"}` | Turn quiet mode on |
| `{"action": "wake"}` | Turn quiet mode off |
| `{"action": "wake", "delay": 300}` | Turn quiet mode off after 300 seconds (up to 3600) |
| `{"action": "public"}` | Turn public mode on |
| `{"action": "private"}` | Turn public mode off |

[`scheduler.md`](../content/contrib/scheduler.md) covers the details, such as
what cancels a delayed wake.

### `GET /state`

Returns both modes and what's on the board. It takes the `state` secret.

```json
{
  "modes": { "quiet": false, "public": false },
  "source": "board",
  "grid": [[8, 5, 12, 12, 15, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], ...],
  "rendered": "HELLO          \n...",
  "timestamp": "2026-06-14T09:30:00.123456-07:00"
}
```

| Field | Meaning |
|---|---|
| `modes` | Always there |
| `source` | `board`: the last message sent. `virtual`: the message waiting while the board is quiet. `empty`: nothing yet, such as just after a restart. |
| `grid` | [Character codes](https://docs.vestaboard.com/docs/charactercodes), one list per row |
| `rendered` | The same as text, one character per tile and one line per row. A color square is its letter, such as `R`. |
| `timestamp` | When that message was sent or fetched. For `virtual`, the time of the request. |

`grid`, `rendered` and `timestamp` are `null` when `source` is `empty`.

Add `?refresh=true` to ask Vestaboard what's on the board instead of using the
last message sent. Don't call it often, since it counts against Vestaboard's
limits. If it fails, you get the last message sent and `"refresh_error": true`.
While the board is quiet, `refresh` does nothing.

### Push

With `[homebridge]` set, every real change of mode sends this to `url`:

```
POST <url>
X-Webhook-Secret: <secret>

{"characteristic": "quiet", "value": true}
```

`characteristic` is `quiet` or `public`, and `value` is `true` or `false`.
Setting a mode it's already in sends nothing. A delayed wake counts when the
board actually wakes: until then, `GET /state` still says `"quiet": true`.
