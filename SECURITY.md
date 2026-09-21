# Security

ElephantTavern is a local-first app. Treat the machine that runs the API as the trust boundary.

## Secrets

- Put provider keys in `.env` (copy from `.env.example`). Never commit `.env`.
- LAN pairing state is `pairings.json` next to your data root. It is gitignored. Rotating it invalidates paired phones.
- Desktop phone HTTPS uses a machine-local CA under `tls/` in the data root (`ca-key.pem` stays on that computer). Rotating that directory invalidates the phone's trust profile.
- Keys, model, budget, and pairing writes are localhost-only (`api/localhost_guard.py`). Phone clients can play after pairing; they cannot change keys.

## Reporting a vulnerability

Use GitHub Security Advisories on this repository. Do not open a public issue for an unreleased vulnerability.

Include: ElephantTavern version or commit, what you expected, what happened, and a minimal reproduction without real API keys.
