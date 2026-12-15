# Security

Steward holds bank connections and financial records, so please treat security reports seriously
and privately.

## Reporting a vulnerability

Don't open a public issue. Use GitHub's **Report a vulnerability** button on the repository's
Security tab (private vulnerability reporting). Include what you found, how to reproduce it and
which version or commit you tested. You'll get a reply as soon as possible; this is a one-person
project, so there's no formal SLA.

## How Steward is meant to be run

Steward is self-hosted software for one household. It is not designed or tested as a public,
multi-tenant web service.

- **Local only by default.** `run.sh` / `run.bat` bind to `127.0.0.1`.
- **Docker requires a password.** The image sets `STEWARD_EXPOSED=1`, and Steward refuses to start
  without a `STEWARD_PASSWORD` of 12+ characters until you add personal sign-ins.
- **Don't put it on the open internet.** Don't forward its port on your router. Reach it from
  outside your home through a VPN (Tailscale, WireGuard). If you put it behind a reverse proxy,
  use HTTPS so the session cookie is marked `Secure`.

## What protects your data

- Plaid access tokens, two-step sign-in secrets and the optional Anthropic key are encrypted with
  Fernet. The key is `data/secret.key` (mode 600). Back it up with the database; keep both private.
- Sign-in uses random session tokens stored only as SHA-256 in `HttpOnly` + `SameSite=Strict`
  cookies, for personal sign-ins and for the shared `STEWARD_PASSWORD` (changing that password
  signs everyone out).
- Personal sign-ins: passwords hashed with scrypt, optional TOTP two-step sign-in with one-time recovery
  codes, and roles (owner, full, read-only).
- Repeated wrong passwords or codes lock that name and address out for 15 minutes, in both
  sign-in modes.
- Changes from other websites are refused (Origin check on every write).
- Uploaded receipts and documents are type-checked by content and served with a sandboxing
  Content-Security-Policy, so an uploaded file can't run script in Steward's origin.
- The read-only API (`/api/v1/`) uses its own bearer token, accepts only GET, and is separate
  from your sign-in.
- Ask Steward's SQL tool runs on a read-only connection with an authorizer that blocks writes,
  `ATTACH`, `PRAGMA` and the tables and columns holding passwords, sessions, settings and tokens.
- Encrypted backups use a passphrase you keep elsewhere; restores refuse path tricks in the archive.

## Your responsibilities

- Never commit `.env` or anything in `data/` (both are gitignored).
- Use your own Plaid keys and follow Plaid's terms for your account.
- Keep the host and the image updated.
