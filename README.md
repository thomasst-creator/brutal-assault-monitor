# Brutal Assault 2027 Natural Stand Ticket Monitor

Cloud-native GitHub Actions monitor that checks [`BA 2027 natural stand [e-ticket]`](https://brutalassault.cz/en/tickets/detail/id/1109) **once per day around 17:00 (`Europe/Vienna`, DST-safe)** and notifies you as soon as tickets become available again (at most 1 alert per day).

## How It Works

- Runs on DST-safe UTC cron slots (`7 15 * * *`, `7 16 * * *`, `43 16 * * *`) guarded by a `17:00–18:30 Europe/Vienna` window and once-per-day state deduplication via `actions/cache`.
- Inspects the `<div class="product_availability">` element on `https://brutalassault.cz/en/tickets/detail/id/1109` (ignoring the product description so `"it will be sold-out"` never causes false alerts).
- Automatically sends notifications via `RESEND_API_KEY` → `BREVO_API_KEY` → `SMTP_USER`+`SMTP_APP_PASSWORD` → **built-in GitHub Issue `@thomasst-creator` email alert** (works out of the box with zero external secrets).
- Runs 100% in the cloud on GitHub Actions (`ubuntu-latest`) with zero external Python dependencies.

## Optional: Direct Email Provider Secrets

GitHub's built-in `@mention` Issue notification works automatically without any secrets. If you also prefer direct emails from GitHub Actions, open **Settings → Secrets and variables → Actions → New repository secret** and add **any one** of the following:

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
