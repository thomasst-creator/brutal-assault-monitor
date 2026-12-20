#!/usr/bin/env python3
"""
Cloud-native availability monitor for Brutal Assault 2027 Natural Stand tickets.

Checks https://brutalassault.cz/en/tickets/detail/id/1109 on a GitHub Actions
schedule and sends an immediate email alert as soon as the ticket leaves the
"Sold out" state. Uses Python 3.12 standard library only (zero pip installs).
"""

from __future__ import annotations

import html
import json
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_TARGET_URL = "https://brutalassault.cz/en/tickets/detail/id/1109"
DEFAULT_RECIPIENT = "thomas.steinkasserer@gmail.com"
DEFAULT_TIMEZONE = "Europe/Vienna"
DEFAULT_STATE_PATH = ".cache/daily_automations/brutal_assault_natural_stand_state.json"

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def now_clock(tz_name: str) -> dict[str, Any]:
    tz = ZoneInfo(tz_name)
    dt = datetime.now(tz)
    return {
        "iso": dt.isoformat(timespec="seconds"),
        "human": dt.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "date": dt.strftime("%Y-%m-%d"),
        "hour": dt.hour,
        "minute": dt.minute,
    }


def should_run_now(
    clock: dict[str, Any],
    state: dict[str, Any],
    min_hhmm: tuple[int, int],
    max_hhmm: tuple[int, int],
    force_run: bool,
) -> tuple[bool, str]:
    if force_run:
        return True, "manual/forced run"

    current = (int(clock["hour"]), int(clock["minute"]))
    if current < min_hhmm or current > max_hhmm:
        return (
            False,
            f"Outside Europe/Vienna window {min_hhmm[0]:02d}:{min_hhmm[1]:02d}-"
            f"{max_hhmm[0]:02d}:{max_hhmm[1]:02d} (now {current[0]:02d}:{current[1]:02d})",
        )

    if state.get("last_checked_date") == clock["date"]:
        return False, f"Already ran today ({clock['date']}) — skipping duplicate cron slot"

    return True, "inside daily window"


def load_json_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[warn] Could not read state file {path}: {exc}", file=sys.stderr)
        return {}


def save_json_state(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fetch_html(url: str, retries: int = 3, timeout: int = 20) -> str:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise RuntimeError(f"Unexpected HTTP status {status}")
                raw = resp.read()
                return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            last_err = exc
            print(f"[warn] Fetch attempt {attempt}/{retries} failed: {exc}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to fetch {url} after {retries} attempts: {last_err}")


def strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_availability_block(page_html: str) -> str:
    """Extract the complete <div class="product_availability">...</div> element."""
    start_match = re.search(
        r'<div\b[^>]*class=["\'][^"\']*\bproduct_availability\b[^"\']*["\'][^>]*>',
        page_html,
        flags=re.IGNORECASE,
    )
    if not start_match:
        raise ValueError(
            "Could not find <div class='product_availability'> on page — "
            "site markup may have changed or an error page was returned."
        )

    pos = start_match.end()
    depth = 1
    token_re = re.compile(r"<(/?)div\b[^>]*>", flags=re.IGNORECASE)
    for match in token_re.finditer(page_html, pos):
        if match.group(1) == "/":
            depth -= 1
            if depth == 0:
                return page_html[start_match.start() : match.end()]
        else:
            depth += 1

    # Fallback slice if markup has an unclosed div
    return page_html[start_match.start() : start_match.start() + 500]


def parse_ticket_status(page_html: str) -> dict[str, Any]:
    title_match = re.search(
        r'<h1\b[^>]*class=["\'][^"\']*product_title[^"\']*["\'][^>]*>(.*?)</h1>',
        page_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    title = strip_tags(title_match.group(1)) if title_match else "BA 2027 natural stand [e-ticket]"

    price_match = re.search(
        r'<p\b[^>]*class=["\'][^"\']*product-price[^"\']*["\'][^>]*>(.*?)</p>',
        page_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    price = strip_tags(price_match.group(1)) if price_match else "N/A"

    avail_block = extract_availability_block(page_html)
    avail_text = strip_tags(avail_block)
    # Remove leading "Available:" label to inspect the actual value
    value_text = re.sub(r"^available\s*:\s*", "", avail_text, flags=re.IGNORECASE).strip()
    lowered = value_text.lower()

    sold_out_markers = (
        "sold out",
        "sold-out",
        "vyprodáno",
        "vyprodano",
        "vypredané",
        "unavailable",
        "not available",
        "out of stock",
    )

    pct_match = re.search(r"(\d+(?:\.\d+)?)\s*%", value_text)
    width_match = re.search(r"width\s*:\s*(\d+(?:\.\d+)?)\s*%", avail_block, flags=re.IGNORECASE)

    if any(marker in lowered for marker in sold_out_markers):
        available = False
        status_label = value_text or "Sold out"
    elif pct_match or width_match:
        pct_val = float((pct_match or width_match).group(1))
        available = pct_val > 0.0
        pct_display = pct_match.group(0) if pct_match else f"{pct_val:.0f}%"
        status_label = f"Available ({pct_display})" if available else "Sold out (0%)"
    elif value_text:
        # Unknown non-empty availability text without sold-out marker -> treat as available
        available = True
        status_label = value_text
    else:
        raise ValueError(f"Empty product_availability block: {avail_block!r}")

    return {
        "title": title,
        "price": price,
        "available": available,
        "status_label": status_label,
        "raw_availability_text": avail_text,
    }


def send_via_resend(
    api_key: str,
    sender: str,
    recipient: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> None:
    payload = json.dumps(
        {
            "from": sender,
            "to": [recipient],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "brutal-assault-monitor/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status not in (200, 201, 202):
            raise RuntimeError(f"Resend API returned HTTP {resp.status}")


def send_via_brevo(
    api_key: str,
    sender_email: str,
    sender_name: str,
    recipient: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> None:
    payload = json.dumps(
        {
            "sender": {"name": sender_name, "email": sender_email},
            "to": [{"email": recipient}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": text_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=payload,
        method="POST",
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status not in (200, 201, 202):
            raise RuntimeError(f"Brevo API returned HTTP {resp.status}")


def send_via_smtp(
    smtp_user: str,
    smtp_password: str,
    recipient: str,
    subject: str,
    html_body: str,
    text_body: str,
    sender_name: str,
) -> None:
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{smtp_user}>"
    msg["To"] = recipient
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(host, port, timeout=25) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(smtp_user, smtp_password)
        server.send_message(msg)


def send_via_github_issue(
    token: str,
    repo: str,
    mention: str,
    subject: str,
    text_body: str,
) -> str:
    mention_handle = mention.lstrip("@").strip()
    mention_line = f"@{mention_handle}\n\n" if mention_handle else ""
    body: dict[str, Any] = {
        "title": subject,
        "body": f"{mention_line}{text_body}\n---\n*Sent automatically via GitHub Actions fallback alert.*",
    }
    if mention_handle:
        body["assignees"] = [mention_handle]

    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "brutal-assault-monitor/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status not in (200, 201):
            raise RuntimeError(f"GitHub Issues API returned HTTP {resp.status}")
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
        return str(data.get("html_url", ""))


def send_cloud_email(
    subject: str,
    html_body: str,
    text_body: str,
    recipient: str,
    dry_run: bool,
) -> str:
    if dry_run:
        print("=== DRY RUN EMAIL PREVIEW ===")
        print(f"To: {recipient}")
        print(f"Subject: {subject}")
        print(text_body)
        print("=============================")
        return "dry_run"

    sender_name = "Brutal Assault Ticket Monitor"
    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    brevo_key = os.getenv("BREVO_API_KEY", "").strip()
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_APP_PASSWORD", "").strip()
    sender_email = os.getenv("SENDER_EMAIL", "").strip()
    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    github_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    github_mention = os.getenv("GITHUB_MENTION", "thomasst-creator").strip()

    errors: list[str] = []

    if resend_key:
        try:
            resend_from = sender_email or f"{sender_name} <onboarding@resend.dev>"
            send_via_resend(resend_key, resend_from, recipient, subject, html_body, text_body)
            return "resend"
        except Exception as exc:
            errors.append(f"Resend failed: {exc}")

    if brevo_key:
        try:
            brevo_from = sender_email or recipient
            send_via_brevo(brevo_key, brevo_from, sender_name, recipient, subject, html_body, text_body)
            return "brevo"
        except Exception as exc:
            errors.append(f"Brevo failed: {exc}")

    if smtp_user and smtp_pass:
        try:
            send_via_smtp(smtp_user, smtp_pass, recipient, subject, html_body, text_body, sender_name)
            return "smtp"
        except Exception as exc:
            errors.append(f"SMTP failed: {exc}")

    if github_token and github_repo:
        try:
            issue_url = send_via_github_issue(github_token, github_repo, github_mention, subject, text_body)
            print(f"[info] Created GitHub alert issue (triggers GitHub email notification): {issue_url}")
            return "github_issue"
        except Exception as exc:
            errors.append(f"GitHub Issue fallback failed: {exc}")

    if not errors:
        raise RuntimeError(
            "No notification provider configured. Add RESEND_API_KEY, BREVO_API_KEY, "
            "SMTP_USER + SMTP_APP_PASSWORD, or run inside GitHub Actions with GITHUB_TOKEN."
        )
    raise RuntimeError("All configured notification providers failed: " + " | ".join(errors))


def build_email_content(
    ticket: dict[str, Any],
    url: str,
    checked_human: str,
    is_test: bool,
) -> tuple[str, str, str]:
    prefix = "[TEST] " if is_test else ""
    if ticket["available"]:
        subject = f"{prefix}Brutal Assault Natural Stand Tickets AVAILABLE NOW! ({ticket['status_label']})"
        headline = "Natural Stand Tickets Are Available Again!"
        badge_bg = "#16a34a"
    else:
        subject = f"{prefix}Brutal Assault Natural Stand Status Check: {ticket['status_label']}"
        headline = "Manual Status Test — Currently Still Sold Out"
        badge_bg = "#dc2626"

    text_body = (
        f"{headline}\n\n"
        f"Ticket: {ticket['title']}\n"
        f"Status: {ticket['status_label']}\n"
        f"Price: {ticket['price']}\n"
        f"Checked: {checked_human}\n\n"
        f"Direct link to buy:\n{url}\n"
    )

    escaped_title = html.escape(ticket["title"])
    escaped_status = html.escape(ticket["status_label"])
    escaped_price = html.escape(ticket["price"])
    escaped_time = html.escape(checked_human)
    escaped_url = html.escape(url, quote=True)

    html_body = f"""<!doctype html>
<html>
  <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #111827; line-height: 1.5; max-width: 600px; margin: 0 auto; padding: 20px;">
    <h2 style="margin-top: 0;">{html.escape(headline)}</h2>
    <table style="border-collapse: collapse; width: 100%; margin: 16px 0; border: 1px solid #e5e7eb;">
      <tr>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb; font-weight: 600; background: #f9fafb; width: 32%;">Ticket</td>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb;">{escaped_title}</td>
      </tr>
      <tr>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb; font-weight: 600; background: #f9fafb;">Status</td>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb;">
          <span style="display: inline-block; padding: 2px 10px; border-radius: 999px; background: {badge_bg}; color: #ffffff; font-weight: 600;">{escaped_status}</span>
        </td>
      </tr>
      <tr>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb; font-weight: 600; background: #f9fafb;">Price</td>
        <td style="padding: 10px 12px; border-bottom: 1px solid #e5e7eb;">{escaped_price}</td>
      </tr>
      <tr>
        <td style="padding: 10px 12px; font-weight: 600; background: #f9fafb;">Checked</td>
        <td style="padding: 10px 12px;">{escaped_time}</td>
      </tr>
    </table>
    <p style="margin: 24px 0;">
      <a href="{escaped_url}" style="display: inline-block; padding: 12px 22px; background: #111827; color: #ffffff; text-decoration: none; border-radius: 6px; font-weight: 600;">
        Open Brutal Assault Ticket Page
      </a>
    </p>
    <p style="font-size: 12px; color: #6b7280;">
      Automated daily check (~17:00 Europe/Vienna) via GitHub Actions (thomasst-creator/brutal-assault-monitor).
    </p>
  </body>
</html>
"""
    return subject, html_body, text_body


def main() -> int:
    target_url = os.getenv("TARGET_URL", DEFAULT_TARGET_URL).strip() or DEFAULT_TARGET_URL
    recipient = os.getenv("RECIPIENT_EMAIL", DEFAULT_RECIPIENT).strip() or DEFAULT_RECIPIENT
    tz_name = os.getenv("TIMEZONE", DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    state_path = Path(os.getenv("STATE_PATH", DEFAULT_STATE_PATH))
    force_send = env_bool("FORCE_SEND", False)
    dry_run = env_bool("DRY_RUN", False)
    notify_when_sold_out = env_bool("NOTIFY_WHEN_SOLD_OUT", False)

    clock = now_clock(tz_name)
    state = load_json_state(state_path)

    allowed, reason = should_run_now(
        clock=clock,
        state=state,
        min_hhmm=(17, 0),
        max_hhmm=(18, 30),
        force_run=force_send or dry_run,
    )
    if not allowed:
        print(f"[info] Skipping run at {clock['human']}: {reason}")
        return 0

    print(f"[info] Checking {target_url} at {clock['human']} ({reason})")
    page_html = fetch_html(target_url)
    ticket = parse_ticket_status(page_html)

    print(
        f"[info] Ticket: {ticket['title']} | Price: {ticket['price']} | "
        f"Available: {ticket['available']} ({ticket['status_label']})"
    )

    already_alerted_today = state.get("last_alert_date") == clock["date"]
    should_notify = False
    is_test_email = False

    if force_send:
        should_notify = True
        is_test_email = not ticket["available"]
    elif ticket["available"] and not already_alerted_today:
        should_notify = True
    elif notify_when_sold_out and not already_alerted_today:
        should_notify = True

    new_state: dict[str, Any] = {
        **state,
        "target_url": target_url,
        "title": ticket["title"],
        "price": ticket["price"],
        "last_available": ticket["available"],
        "last_status_label": ticket["status_label"],
        "last_checked_at": clock["iso"],
    }
    if not dry_run:
        new_state["last_checked_date"] = clock["date"]

    if should_notify:
        subject, html_body, text_body = build_email_content(
            ticket=ticket,
            url=target_url,
            checked_human=clock["human"],
            is_test=is_test_email,
        )
        provider = send_cloud_email(
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            recipient=recipient,
            dry_run=dry_run,
        )
        print(f"[info] Alert email handled via '{provider}' -> {recipient}")
        if not dry_run:
            new_state["last_alert_sent_at"] = clock["iso"]
            new_state["last_alert_date"] = clock["date"]
    else:
        if already_alerted_today:
            print(f"[info] Already sent an email today ({clock['date']}) — skipping duplicate.")
        else:
            print("[info] Still sold out — no email sent.")

    save_json_state(state_path, new_state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
