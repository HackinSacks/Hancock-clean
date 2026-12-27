# Security Policy

## Supported versions

Only the latest commit on `main` is supported.

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Report privately to the maintainer, Johnny Watters (`0ai-Cyberviser`), through a
[GitHub private vulnerability report](https://github.com/HackinSacks/Hancock-clean/security/advisories/new)
if available, or by email at `0ai@cyberviserai.com`.

Include:

- a description of the issue and its impact
- the affected file(s), endpoint(s), or configuration
- minimal steps to reproduce in a local or otherwise authorized environment

You can expect an acknowledgement within a few days. Please allow time for a fix
before any public disclosure.

## Deployment notes

- The API binds to `0.0.0.0` by default. Set `HANCOCK_API_KEY` and restrict network
  exposure (firewall, reverse proxy, or `--host 127.0.0.1`) before running it outside a
  trusted machine.
- Set `HANCOCK_WEBHOOK_SECRET` so `/v1/webhook` verifies the `X-Hancock-Signature` HMAC.
- Never commit `.env` or API keys; use `.env.example` as the template.
