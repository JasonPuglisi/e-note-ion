# message.json

Messages from friends, sent from an iOS Shortcut or any HTTP client. Each friend
has their own passphrase, which sets the name and color shown.

```
[R] FROM ALICE
HEY, THE FOOD
IS READY!
```

## Requirements

- An endpoint your friends' phones can reach. See
  [webhook TLS setup](../../docs/webhook-reverse-proxy.md).
- A writable `config.toml`: registering a friend saves to it.

## Configuration

1. Turn on the webhook listener and restart:

   ```toml
   [webhook]
   bind = "0.0.0.0"  # accept connections from other devices and from Docker
   ```

2. Copy the admin secret from the log. The first start prints it once, after
   `Webhook credential auto-generated for 'message'`. To get a new one, delete
   `[webhook.credentials.message.admin]` and restart.
3. [Register a friend](#registering-a-friend) with the admin Shortcut.
4. [Send them the friend Shortcut](#the-friend-shortcut).

It doesn't need to be in `content_enabled`.

### Registering a friend

Import `content/contrib/shortcuts/Register Vestaboard Friend.shortcut` and enter
your webhook URL and the admin secret. It asks for a name and color, makes a
random three-word passphrase, registers it, and opens the share sheet so you can
send the passphrase to your friend.

It shares the passphrase even if the board rejected the registration, so check
the log for `registered friend` or `registration rejected`.

Registering the same name again replaces that friend's color and passphrase. To
remove a friend, delete `[message.friends.<name>]` and
`[webhook.credentials.message.friend.<name>]` from `config.toml` and restart.

### The friend Shortcut

To share a copy that asks your friend only for their passphrase:

1. Import `content/contrib/shortcuts/Message Vestaboard.shortcut` and enter your
   webhook URL.
2. Open it → **ⓘ** → **Import Questions**, and delete the `Webhook URL` question.
   Your URL is now built in.
3. Rename it, e.g. "Message Alex's Vestaboard".
4. Share it with an iCloud link.

Your friend can paste the passphrase alone or the whole message you sent them.

### Changing a color by hand

Edit the friend's section and restart:

```toml
[message.friends.alice]
color = "R"
```

Colors are `R` red, `O` orange, `Y` yellow, `G` green, `B` blue, `V` violet,
`W` white, `K` black and `H` heart.

## Display

- Row 1 is the color, `FROM`, and the name, cut to 8 characters on a Note or 15
  on a Flagship.
- The message fills the remaining rows. It wraps between words, and `...` marks
  anything that didn't fit.

## Schedule

| Template | Runs | Hold | Timeout | Priority | Public mode |
|---|---|---|---|---|---|
| `notification` | When a message arrives | 120 s | 600 s | 8 | Hidden |

`hold`, `timeout`, `priority` and `private` can be changed with a
[schedule override](../README.md#schedule-overrides).

- Ordinary content gives way once it has been up for a minute
  (`[scheduler].min_hold`).
- Content at priority 8 or above, such as BART, an outage or Plex, finishes
  first. During Plex, a message waits for a pause or stop, and is dropped after
  10 minutes.
- A new message from the same friend replaces one still waiting.

## Webhook reference

`POST /webhook/message`, with the secret in an `X-Webhook-Secret` header. The
response is `200` even when the request is rejected; the log says why.

### Send a message

Use the friend's passphrase as the secret.

```json
{"message": "Hey, the food is ready!"}
```

Line breaks start new rows. Color codes aren't interpreted: `[R]` shows as `R`.

### Register a friend

Use the admin secret. Friends' passphrases can't register anyone.

```json
{
  "action": "register",
  "name": "alice",
  "color": "Red",
  "passphrase": "river-candle-bench"
}
```

| Field | Required | Description |
|---|---|---|
| `action` | Yes | `"register"` |
| `name` | Yes | Letters, digits, `-` and `_`, starting with a letter or digit. Spaces become hyphens and it's lowercased. `admin` is reserved |
| `color` | No | Name or letter from the list above. Default: white |
| `passphrase` | Yes | At least 8 characters |

## Security

- Only the admin secret can register friends.
- Passphrases work only on this endpoint, and `config.toml` holds only argon2id
  hashes of them.
- The admin Shortcut contains your admin secret. Don't share your copy.
- A Shortcut contains whatever was typed into it. Share links privately.

## Building the Shortcuts yourself

You name a variable in Shortcuts where you use it: tap it in a later action and
rename it there. JSON bodies don't need a `Content-Type` header.

**Register Vestaboard Friend**

1. **Ask for Input** (Text, one line): "What's your friend's name?" → `name`
2. **List**: Red, Orange, Yellow, Green, Blue, Violet, White, Black, Heart
3. **Choose from List** → `color`
4. **Text**: the contents of `content/contrib/message-wordlist.txt`, one word per
   line
5. **Split Text** by new lines
6. **Get Item from List**, Random Item, three times → `word1`, `word2`, `word3`
7. **Text**: `word1`-`word2`-`word3` → `passphrase`
8. **Text**: the admin secret → `secret`
9. **Get Contents of URL**: `https://<your-webhook-url>/webhook/message`
   - Method: POST
   - Header: `X-Webhook-Secret` = `secret`
   - Body: JSON, with Text keys `action` = `register`, `name`, `color` and
     `passphrase`
10. **Text**: "Message my Vestaboard! Your passphrase: `passphrase`"
11. **Share** that text
12. **ⓘ** → **Import Questions**: one for the URL, one for the text in step 8

**Message Vestaboard**

1. **Ask for Input** (Text, one line): "What do you want to say?" → `message`
2. **Text**: the passphrase
3. **Split Text** by the custom separator `: ` (colon, space)
4. **Get Item from List**, Last Item → `passphrase`. This accepts either the bare
   passphrase or the whole shared message.
5. **Get Contents of URL**: `https://<your-webhook-url>/webhook/message`
   - Method: POST
   - Header: `X-Webhook-Secret` = `passphrase`
   - Body: JSON, with a Text key `message`
6. Optional: **Show Alert** with a confirmation. The prebuilt one picks a random
   line.
7. **ⓘ** → **Import Questions**: `Webhook URL` for the URL, `Passphrase` for the
   text in step 2

## Keeping data current

Nothing to maintain. The wordlist is static.
