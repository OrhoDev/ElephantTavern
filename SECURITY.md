# Security

ElephantTavern is a local-first app. Treat the machine that runs the API as the trust boundary.

## Secrets

- Provider keys live in `.env`. Setup writes them; copying `.env.example` is optional. Never commit `.env`.
- LAN pairing state is `pairings.json` next to your data root. It is gitignored. Rotating it invalidates paired phones. Claim codes last 8 minutes (single-use). Device tokens last 14 days, are stored hashed, and are issued as an HttpOnly cookie (`Secure` on HTTPS). The SPA does not write a JS-readable pairing cookie.
- Desktop HTTP is loopback-only (`127.0.0.1:8000`). Phones pair on HTTPS `:8443`. When the local CA exists, LAN HTTP claim and play are refused (`HTTPS required`). Do not trust `X-Forwarded-Proto` from a LAN peer. First HTTPS visit is trust-on-first-use until you install the CA from Settings → Phone on the computer.
- Desktop phone HTTPS uses a machine-local CA under `tls/` in the data root (`ca-key.pem` stays on that computer). Rotating that directory invalidates the phone's trust profile.
- Keys, model, budget, and pairing writes are localhost-only (`api/localhost_guard.py`). Phone clients can play after pairing; they cannot change keys.

## Reporting a vulnerability

Use GitHub Security Advisories on this repository. Do not open a public issue for an unreleased vulnerability.

Include: ElephantTavern version or commit, what you expected, what happened, and a minimal reproduction without real API keys.
