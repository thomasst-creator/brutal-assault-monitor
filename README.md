# Brutal Assault 2027 Natural Stand Ticket Monitor

Cloud-native GitHub Actions monitor that checks [`BA 2027 natural stand [e-ticket]`](https://brutalassault.cz/en/tickets/detail/id/1109) **every hour** (at `:17` past each hour, 24/7) and immediately emails `thomas.steinkasserer@gmail.com` as soon as tickets become available again.

## How It Works

- Inspects the `<div class="product_availability">` element on `https://brutalassault.cz/en/tickets/detail/id/1109` (ignoring the product description so `"it will be sold-out"` never causes false alerts).
- Persists state between runs via `actions/cache` so you receive **one** immediate alert per restock (and automatically resets if the tickets sell out again and later come back in stock).
- Runs 100% in the cloud on GitHub Actions (`ubuntu-latest`) with zero external Python dependencies.

## One-Time Setup: Add 1 Email Secret

Open **Settings → Secrets and variables → Actions → New repository secret** in this repository and configure **any one** of the following providers:

### Option A — Resend (Recommended, 1 secret)
- `RESEND_API_KEY`: Your Resend API key

### Option B — Gmail SMTP (2 secrets)
- `SMTP_USER`: `thomas.steinkasserer@gmail.com`
- `SMTP_APP_PASSWORD`: Your 16-character Google App Password (requires 2FA enabled on your Google account)

### Option C — Brevo (1 secret)
- `BREVO_API_KEY`: Your Brevo transactional API key

*(Optional: set `SENDER_EMAIL` if you want to override the default sender address for Resend/Brevo.)*

## Manual Test Run

Go to **Actions → Brutal Assault Natural Stand Monitor (Hourly) → Run workflow**:
- Set `force_send = true` to send a `[TEST]` status email right away and confirm email delivery works.
- Set `dry_run = true` to inspect the output in the workflow logs without sending an email.
