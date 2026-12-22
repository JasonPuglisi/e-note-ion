# Security Policy

## Reporting a vulnerability

Please don't report security problems in public GitHub issues. Open a
[GitHub Security Advisory](https://github.com/JasonPuglisi/e-note-ion/security/advisories/new)
instead, which is private. Include the problem, the steps to reproduce it, and
what it could lead to.

## Running it safely

**Keep `config.toml` private.** It holds your Vestaboard key and every
integration's credentials. It's git-ignored: never commit it, build it into an
image, or put secrets in content JSON files. With Docker, mount it when you run
the container.

**Be careful how you expose the webhook listener.** It's off unless `config.toml`
has a `[webhook]` section, and it only accepts connections from its own host
until you change `bind`. If it can be reached from the internet:

- put HTTPS in front of it, because the listener speaks plain HTTP
- add rate limiting there, because the listener has none

[Webhooks](docs/webhook-reverse-proxy.md) covers both.
