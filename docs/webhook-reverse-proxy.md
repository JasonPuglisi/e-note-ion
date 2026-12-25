# Webhooks

Webhooks let other apps push to the board: Plex, Notion, friends' messages, dive
dates, and quiet or public mode from your phone. The same listener serves
[`GET /health`](health-alerts.md) and [`GET /state`](homebridge.md#get-state).

This page covers turning it on, then reaching it safely from outside your home.

## Turn it on

**1. Add this to `config.toml`:**

```toml
[webhook]
bind = "0.0.0.0"
# port = 8080
```

If you copied `config.example.toml`, uncomment its `[webhook]` line instead
of adding a second section. New copies leave the listener off by default.
Existing configurations still run the listener whenever `[webhook]` exists.
To turn it off, remove that section and any `[webhook.credentials.…]` sections
under it, then restart.

Without `bind`, only the machine running the app can connect. In Docker that
means only the container itself, so you need `0.0.0.0` unless a proxy shares the
container's network, as in [Docker Compose](#docker-compose) below.

**2. With Docker, publish the port.** Add one of these to `docker run`:

| Option | Who can connect |
|---|---|
| `-p 8080:8080` | Your network |
| `-p 127.0.0.1:8080:8080` | Only that machine, for a reverse proxy running on it |

The Unraid template maps it to port `32800` on the server.

**3. Restart, and copy the secrets from the log.** On first start the app makes a
separate secret for each of `diving`, `health`, `message`, `notion`, `plex`,
`scheduler` and `state`:

```
Webhook credential auto-generated for 'plex' and saved to config.toml as [webhook.credentials.plex]. Copy this into your webhook sender (as X-Webhook-Secret header or ?secret= query param): <secret>
```

Each secret is shown once, because the app keeps only a hash of it. To replace
one, delete its section from `config.toml` and restart.

## Send a request

```bash
curl -X POST http://<host>:8080/webhook/scheduler \
  -H "X-Webhook-Secret: <scheduler secret>" \
  -H "Content-Type: application/json" \
  -d '{"action": "quiet"}'
```

If a sender can't set headers, add `?secret=<secret>` to the URL instead. Prefer
the header: URLs tend to end up in other services' logs.

Each integration's guide has its payload:
[diving](../content/contrib/diving.md), [message](../content/contrib/message.md),
[notion](../content/contrib/notion.md), [plex](../content/contrib/plex.md) and
[scheduler](../content/contrib/scheduler.md).

| Status | Meaning |
|---|---|
| `200` | Accepted. The body is `Enqueued`, `Interrupted` or `Discarded`. `Discarded` means the request queued no message itself. That's always so for `plex`, `scheduler` and `diving`. Anywhere else, check the log. |
| `400` | The body isn't valid JSON, or its length is negative. Anything past 64 KB is cut off. |
| `401` | The secret is missing, wrong, or for something else |
| `404` | Wrong path, or that integration has no webhook |
| `500` | The integration rejected the request. The log says why. |
| `503` | Too many secrets are being checked at once. Try again shortly. |

A request has 20 seconds to arrive, and up to 32 connections can be open at once.
Past either limit, the connection is closed without a response.

## Do you need HTTPS?

The listener speaks plain HTTP, so anyone on the path can read the secret.

- **Senders on your own network,** such as Plex or a phone on Wi-Fi: plain HTTP is
  fine.
- **Senders outside it,** such as Notion or a phone on cellular: use one of the
  options below. Neither of the first two needs port forwarding on your router.

| Option | Use it when |
|---|---|
| [Cloudflare Tunnel](#option-1--cloudflare-tunnel) | A service or person outside needs to reach it, and you have a domain on Cloudflare |
| [Tailscale](#option-2--tailscale) | Every sender is a device of yours. No domain needed. |
| [Your own reverse proxy](#option-3--your-own-reverse-proxy) | You already run nginx, Caddy or similar |

If it's reachable from the internet, add [rate limiting](#rate-limiting) too.

## Option 1 — Cloudflare Tunnel

[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/)
gives the listener a public `https://` address and handles the certificate. A
small `cloudflared` container makes the connection outward.

You need a domain on Cloudflare. The free `*.trycloudflare.com` addresses don't
need one, but they change every time and are only
[meant for testing](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/).

### Create the tunnel

1. In the [Cloudflare dashboard](https://dash.cloudflare.com/), go to
   **Networking → Tunnels** and select **Create a tunnel**.
2. Name it, and copy the token: the long string in the install command it shows.
   Treat it like a password.
3. Start `cloudflared` with that token, using one of the sections below.
4. On the tunnel's **Routes** tab, select **Add route → Published application**.
   Choose a hostname, and set the service URL from the section you used.

Your webhook URLs are then `https://<your-hostname>/webhook/<integration>`.

### Docker Compose

Here `cloudflared` shares e-note-ion's network, so you don't need `bind` or a
published port. **Service URL:** `http://localhost:8080`

```yaml
services:
  e-note-ion:
    image: ghcr.io/jasonpuglisi/e-note-ion:latest
    restart: unless-stopped
    volumes:
      - ./config.toml:/app/config.toml
      - data:/app/data

  cloudflared:
    image: cloudflare/cloudflared:latest
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      - TUNNEL_TOKEN=${TUNNEL_TOKEN}
    network_mode: service:e-note-ion
    depends_on:
      - e-note-ion

volumes:
  data:
```

Put `TUNNEL_TOKEN=<token>` in a `.env` file next to it, and don't commit that
file.

### Unraid

1. Turn on the listener with `bind = "0.0.0.0"`, and check that the webhook port
   is mapped in e-note-ion's Docker settings (`32800` by default).
2. In **Community Applications**, install a **cloudflared** template and give it
   the token. Depending on the template, that's a `TUNNEL_TOKEN` variable or part
   of **Post Arguments**.

**Service URL:** `http://<unraid-ip>:32800`

`http://e-note-ion:8080` only works if both containers are on the same custom
Docker network. On the default `bridge` network, containers
[can't find each other by name](https://docs.docker.com/engine/network/drivers/bridge/).

## Option 2 — Tailscale

Tailscale encrypts everything between your devices, so plain HTTP over it is
safe.

1. Put the server and the sending device on the same tailnet.
2. [Turn on the listener](#turn-it-on) with `bind = "0.0.0.0"`.
3. Send to the server's Tailscale address and the published port, such as
   `http://100.x.x.x:8080/webhook/<integration>`, or port `32800` on Unraid.

## Option 3 — Your own reverse proxy

Point it at the published port and set up HTTPS the way you usually do. The
secret arrives in the `X-Webhook-Secret` header or the `secret` query parameter.
Neither needs rewriting.

## Rate limiting

The listener has no rate limiting. If it's reachable from the internet, add some
in front, so nobody can keep guessing secrets. Cover every path that takes one:
`/webhook/`, `/health` and `/state`.

### Cloudflare (free plan)

The free plan includes
[one rule](https://developers.cloudflare.com/waf/rate-limiting-rules/). In your
domain's dashboard, open **Security rules** and select **Create rule → Rate
limiting rules**:

| Field | Value |
|---|---|
| Rule name | `Webhook rate limit` |
| When requests match | `URI Path` contains `/webhook/`, **or** equals `/health`, **or** equals `/state` |
| With the same characteristics | IP |
| When rate exceeds | 5 requests in 10 seconds |
| Then take action | Block, for 10 seconds |

The free plan fixes both times at 10 seconds, and matches on the path but not
the hostname, so the rule covers your whole domain. Blocked requests never reach
your server.

### Nginx

```nginx
# In the http block:
limit_req_zone $binary_remote_addr zone=webhook:10m rate=15r/m;

# In the server block:
location ~ ^/(webhook/|health$|state$) {
    limit_req zone=webhook burst=5 nodelay;
    limit_req_status 429;    # the default, 503, is what /health sends when something is wrong
    proxy_pass http://127.0.0.1:8080;
}
```

### Caddy

Caddy has no built-in rate limiting. Use the
[`caddy-ratelimit`](https://github.com/mholt/caddy-ratelimit) plugin, or
Cloudflare's rule if your domain goes through it.
