# scheduler

Remote control for the whole board, by webhook. It has two switches:

- **Quiet mode** stops updates to the board, e.g. while you sleep. Content keeps
  running in the background, so the board catches up as soon as it wakes.
- **Public mode** hides personal templates, e.g. when you have guests.

Both are saved in `config.toml` and survive restarts. You can use them from iOS
Shortcuts (below) or as
[Apple Home switches](../../docs/homebridge.md).

## Configuration

1. Turn on the webhook listener and restart:

   ```toml
   [webhook]
   bind = "0.0.0.0"  # accept connections from other devices and from Docker
   ```

2. Copy the secret from the log. The first start prints it once, after
   `Webhook credential auto-generated for 'scheduler'`. To get a new one, delete
   `[webhook.credentials.scheduler]` and restart.
3. Make the endpoint reachable from your phone. See
   [webhook TLS setup](../../docs/webhook-reverse-proxy.md).

It doesn't need to be in `content_enabled`.

To set the starting state by hand, edit `config.toml` and restart:

```toml
[scheduler]
quiet = false
public = false
```

## Webhook reference

`POST /webhook/scheduler`, with the secret in an `X-Webhook-Secret` header
(preferred) or a `?secret=` parameter.

| Body | What it does |
|---|---|
| `{"action": "quiet"}` | Turns quiet mode on |
| `{"action": "wake"}` | Turns quiet mode off |
| `{"action": "wake", "delay": 300}` | Turns quiet mode off in 300 seconds |
| `{"action": "public"}` | Turns public mode on |
| `{"action": "private"}` | Turns public mode off |

`delay` is a number of seconds from `0` to `3600`, and works only with `wake`. A
bad `action` or `delay` returns a 500 error. Repeating an action is harmless.

## Quiet mode

The board keeps whatever it was showing. Behind the scenes, templates still run
and take turns as usual, and live ones keep refreshing. On wake, the board shows
the latest result within about a second.

### Delayed wake

Use a delay when your alarm triggers the wake, so the board doesn't start
flipping while it's still ringing. The latest command wins:

| State | Command | Result |
|---|---|---|
| Quiet | `wake` with a delay | Stays quiet, then wakes |
| Quiet, wake pending | `quiet` | Cancels the wake |
| Quiet, wake pending | `wake` | Wakes now |
| Quiet, wake pending | `wake` with a delay | Starts over with the new delay |
| Awake | `wake` with a delay | Nothing |

A pending wake survives a restart. If it came due while e-note-ion was stopped,
the board wakes at startup. The deadline is kept in `data/quiet.json`.

> Any other automation that sends a plain `wake` during the delay wakes the board
> right away. A common one is a Focus that turns on when Sleep ends. Give it the
> same delay.

### The board's own quiet hours

Vestaboard's built-in quiet hours are separate. While they're on, the board
refuses updates even if quiet mode is off. Most people can turn them off and use
quiet mode instead.

## Public mode

Templates marked `private` stop showing right away. If one is on the board, it's
replaced by the next public message, or the board is cleared, even in quiet mode.
Each integration's guide says which of its templates are hidden. To change one,
set `private` in a [schedule override](../README.md#schedule-overrides).

## iOS Shortcuts

You need iOS 18 or later.

### 1. Add the Shortcuts

Import these from `content/contrib/shortcuts/` and enter your webhook URL and
secret in each:

- `Vestaboard Quiet.shortcut`
- `Vestaboard Wake.shortcut`
- `Vestaboard Public.shortcut`
- `Vestaboard Private.shortcut`

For a delayed wake, duplicate "Vestaboard Wake", name it "Vestaboard Wake
(Delayed)", and add a Number key `delay` to its JSON body, e.g. `300`.

To build one yourself:

1. **Text**: your webhook secret. Name the result `secret`.
2. **Get Contents of URL**: `https://<your-webhook-url>/webhook/scheduler`
   - Method: POST
   - Header: `X-Webhook-Secret` = `secret`
   - Body: JSON, with a Text key `action` = `quiet`, `wake`, `public` or `private`
3. To share it without your details, open **ⓘ** → **Import Questions** and add
   one for the URL and one for the secret text.

### 2. Run them automatically

| Trigger | Shortcut |
|---|---|
| Sleep: Bedtime Begins | Vestaboard Quiet |
| Sleep: Waking Up | Vestaboard Wake (Delayed) |
| Do Not Disturb turns on | Vestaboard Quiet |
| Personal, Work or another Focus turns on | Vestaboard Wake |
| Leave home | Vestaboard Public |
| Arrive home | Vestaboard Private |

On current iOS, open the shortcut → **Edit** → **Automation** and choose a
trigger. To stop it asking first, turn on **Allow Running When Locked** under
**Privacy** in the shortcut's settings
([Apple's steps](https://support.apple.com/guide/shortcuts/add-automations-apdfbdbd7123/ios)).
On older versions, use the **Automation** tab → **+**, add a **Run Shortcut**
action, and turn off **Notify When Run**.

**Sleep** triggers need a sleep schedule in the Health app.

**Focus:** use "turns on" triggers only. Sleep has no on and off triggers like
other Focuses, and Waking Up fires only from the sleep schedule, not when you
switch out of Sleep yourself. Sort each Focus into quiet or wake, and switching
between them does the rest. If you sometimes have no Focus on, also add "Do Not
Disturb turns off" → Vestaboard Wake. Apple's list of triggers that can run
without asking names Do Not Disturb but no other Focus, so test yours.

**Leave and Arrive** need an area of at least about 100 m, and can lag in Low
Power Mode.

## Keeping data current

Apple changes the Shortcuts menus between iOS versions. The webhook itself needs
no upkeep.
