import os
import smtplib
import ssl
from email.utils import parseaddr
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from flask import current_app


def _api_provider():
    provider = (os.getenv("MAIL_PROVIDER") or "").strip().lower()
    if provider == "resend" and os.getenv("RESEND_API_KEY"):
        return "resend"
    if provider == "brevo" and os.getenv("BREVO_API_KEY"):
        return "brevo"
    return ""


def _send_via_api(provider, to_email, subject, text_content, html_content=None):
    import requests
    mail_from = os.getenv("MAIL_FROM") or current_app.config.get("SMTP_FROM") or ""
    if not mail_from:
        return False, "MAIL_FROM is not set."
    try:
        if provider == "resend":
            payload = {"from": mail_from, "to": [to_email], "subject": subject, "text": text_content}
            if html_content:
                payload["html"] = html_content
            resp = requests.post(
                "https://api.resend.com/emails",
                headers={"Authorization": "Bearer " + os.getenv("RESEND_API_KEY", ""), "Content-Type": "application/json"},
                json=payload, timeout=15)
        else:
            name, addr = parseaddr(mail_from)
            sender = {"email": addr or mail_from}
            if name:
                sender["name"] = name
            payload = {"sender": sender, "to": [{"email": to_email}], "subject": subject, "textContent": text_content}
            if html_content:
                payload["htmlContent"] = html_content
            resp = requests.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": os.getenv("BREVO_API_KEY", ""), "Content-Type": "application/json"},
                json=payload, timeout=15)
        if resp.status_code >= 400:
            current_app.logger.error("Email API (%s) returned HTTP %s", provider, resp.status_code)
            return False, "Email service (%s) rejected the request (HTTP %s). Check that MAIL_FROM is a verified sender." % (provider, resp.status_code)
        return True, "Email sent successfully."
    except Exception as exc:
        current_app.logger.error("Email API (%s) failed: %s", provider, type(exc).__name__)
        return False, "%s while contacting the email service." % type(exc).__name__


def is_smtp_configured():
    if _api_provider():
        return True
    host = current_app.config.get("SMTP_HOST", "")
    port = current_app.config.get("SMTP_PORT", 587)
    user = current_app.config.get("SMTP_USER", "")
    pwd = current_app.config.get("SMTP_PASSWORD", "")
    return bool(host and user and pwd)


def get_email_status():
    provider = _api_provider()
    if provider:
        return {"status": "ok", "message": "Email configured via %s (HTTPS API)" % provider.capitalize(), "configured": True}
    configured = is_smtp_configured()
    if not configured:
        return {
            "status": "disabled",
            "message": "SMTP not configured. Add SMTP_HOST, SMTP_USER, and SMTP_PASSWORD to .env.",
            "configured": False,
        }
    port = current_app.config.get("SMTP_PORT", 587)
    mode_str = "SSL" if int(port) == 465 else "STARTTLS"
    return {
        "status": "ok",
        "message": f"SMTP configured ({current_app.config.get('SMTP_HOST')}:{port} via {mode_str})",
        "configured": True,
    }


def send_email(to_email, subject, text_content, html_content=None):
    provider = _api_provider()
    if provider:
        return _send_via_api(provider, to_email, subject, text_content, html_content)
    if not is_smtp_configured():
        current_app.logger.warning("Email not sent: SMTP is not configured in .env.")
        return False, "SMTP is not configured in .env."

    host = current_app.config.get("SMTP_HOST")
    port = int(current_app.config.get("SMTP_PORT", 587))
    user = current_app.config.get("SMTP_USER")
    password = current_app.config.get("SMTP_PASSWORD")
    sender = current_app.config.get("SMTP_FROM") or user
    use_tls = current_app.config.get("SMTP_USE_TLS", True)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email

    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    if html_content:
        msg.attach(MIMEText(html_content, "html", "utf-8"))

    try:
        if port == 465:
            # Direct SSL with default SSL context (no STARTTLS)
            context = ssl.create_default_context()
            server = smtplib.SMTP_SSL(host, port, context=context, timeout=15)
        else:
            # Plain or STARTTLS connection
            server = smtplib.SMTP(host, port, timeout=15)
            if use_tls:
                context = ssl.create_default_context()
                server.starttls(context=context)

        server.login(user, password)
        server.send_message(msg)
        server.quit()
        return True, "Email sent successfully."
    except Exception as exc:
        err_msg = str(exc)
        # Ensure password is never exposed in error message
        if password and password in err_msg:
            err_msg = err_msg.replace(password, "[REDACTED]")
        current_app.logger.error("Failed to send email: %s", err_msg)
        return False, f"{type(exc).__name__}: {err_msg}"



def render_otp_email(code, purpose_label="verification"):
    text = (
        f"CampusPulse Security Code\n\n"
        f"Your {purpose_label} code is: {code}\n\n"
        f"This code will expire in 10 minutes. If you did not request this, please ignore this email.\n"
    )
    html = f"""
    <!doctype html>
    <html>
    <head>
      <meta charset="utf-8">
      <style>
        body {{ margin: 0; padding: 0; background-color: #08111e; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #edf5f7; }}
        .card {{ max-width: 460px; margin: 32px auto; background: #0d1929; border: 1px solid rgba(168, 190, 215, 0.16); border-radius: 14px; padding: 32px; box-shadow: 0 20px 50px rgba(2, 8, 18, 0.4); }}
        .brand {{ color: #36d7bd; font-size: 18px; font-weight: 700; text-decoration: none; display: inline-block; margin-bottom: 24px; }}
        h1 {{ font-size: 20px; font-weight: 600; color: #f0f6fc; margin: 0 0 12px; }}
        p {{ font-size: 14px; line-height: 1.5; color: #a5b4c5; margin: 0 0 20px; }}
        .otp-box {{ background: rgba(54, 215, 189, 0.08); border: 1px solid rgba(54, 215, 189, 0.3); border-radius: 10px; padding: 18px; text-align: center; margin: 24px 0; }}
        .otp-code {{ font-size: 32px; font-weight: 700; letter-spacing: 8px; color: #36d7bd; font-family: monospace; }}
        .foot {{ margin-top: 28px; padding-top: 16px; border-top: 1px solid rgba(168, 190, 215, 0.12); font-size: 11px; color: #6e7f94; text-align: center; }}
      </style>
    </head>
    <body>
      <div class="card">
        <a class="brand" href="#">CampusPulse</a>
        <h1>{purpose_label.capitalize()} code</h1>
        <p>Use the 6-digit one-time code below to complete your {purpose_label}. This code is valid for 10 minutes.</p>
        <div class="otp-box">
          <div class="otp-code">{code}</div>
        </div>
        <p>If you did not request this security code, please ignore this email or review your account settings.</p>
        <div class="foot">Simulation-only environment · CampusPulse Security Operations</div>
      </div>
    </body>
    </html>
    """
    return text, html
