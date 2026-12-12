"""Unified email sender supporting smtp, resend, brevo, and console (dev only)."""
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Tuple
import requests

logger = logging.getLogger("mailer")


def send_email(to_email: str, subject: str, body: str) -> Tuple[bool, str]:
    """Send an email using MAIL_PROVIDER (smtp|resend|brevo|console). Never logs secrets."""
    provider = (os.getenv("MAIL_PROVIDER") or "").strip().lower()
    mail_from = os.getenv("MAIL_FROM") or os.getenv("SMTP_FROM") or "noreply@campus.edu"
    is_prod = os.getenv("APP_ENV", "").lower() == "production"

    if not provider:
        if not is_prod and os.getenv("SMTP_HOST"):
            provider = "smtp"
        elif not is_prod:
            provider = "console"
        else:
            return False, "Email is not set up on this server"

    if provider == "console":
        if is_prod:
            return False, "Email is not set up on this server"
        logger.info("[MAIL-CONSOLE] to=%s subject=%s", to_email, subject)
        return True, "sent (console)"

    if provider == "resend":
        api_key = os.getenv("RESEND_API_KEY", "")
        if not api_key:
            return False, "Email is not set up on this server"
        try:
            r = requests.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"from": mail_from, "to": [to_email], "subject": subject, "text": body},
                timeout=10,
            )
            r.raise_for_status()
            return True, "sent (resend)"
        except Exception:
            return False, "Failed to send email via Resend"

    if provider == "brevo":
        api_key = os.getenv("BREVO_API_KEY", "")
        if not api_key:
            return False, "Email is not set up on this server"
        try:
            r = requests.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": api_key, "Content-Type": "application/json"},
                json={"sender": {"email": mail_from}, "to": [{"email": to_email}], "subject": subject, "textContent": body},
                timeout=10,
            )
            r.raise_for_status()
            return True, "sent (brevo)"
        except Exception:
            return False, "Failed to send email via Brevo"

    if provider == "smtp":
        host = os.getenv("SMTP_HOST", "")
        user = os.getenv("SMTP_USER", "")
        pw = os.getenv("SMTP_PASSWORD", "")
        port = int(os.getenv("SMTP_PORT", "587"))
        if not host:
            return False, "Email is not set up on this server"
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = mail_from
            msg["To"] = to_email
            msg.set_content(body)
            with smtplib.SMTP(host, port, timeout=10) as s:
                if os.getenv("SMTP_USE_TLS", "true").lower() == "true":
                    s.starttls()
                if user and pw:
                    s.login(user, pw)
                s.send_message(msg)
            return True, "sent (smtp)"
        except Exception:
            return False, "Failed to send email via SMTP"

    return False, "Email is not set up on this server"
