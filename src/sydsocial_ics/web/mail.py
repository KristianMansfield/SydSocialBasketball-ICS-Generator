"""Send plain-text email over SMTP (docs/decisions.md, #9).

With no MAIL_SERVER configured the message is logged instead of sent. When
the app is in TESTING mode, sent messages are also collected in ``outbox()``.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

from flask import current_app

log = logging.getLogger(__name__)


def outbox() -> list[EmailMessage]:
    """Messages sent while TESTING (for tests)."""
    return current_app.extensions.setdefault("sydsocial_outbox", [])


def send_email(to: str, subject: str, body: str, unsubscribe_url: str | None = None) -> None:
    cfg = current_app.config
    msg = EmailMessage()
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    from_domain = parseaddr(cfg["MAIL_FROM"])[1].rpartition("@")[2] or None
    msg["Message-ID"] = make_msgid(domain=from_domain)
    if unsubscribe_url:
        # Lets mail apps show their own "Unsubscribe" button (RFC 2369, RFC 8058).
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(body)

    if current_app.testing:
        outbox().append(msg)
        return

    if not cfg["MAIL_SERVER"]:
        log.info(
            "MAIL_SERVER not set; not sending this email:\nTo: %s\nSubject: %s\n\n%s",
            to, subject, body,
        )
        return

    security = cfg["MAIL_SECURITY"].lower()
    smtp_class = smtplib.SMTP_SSL if security == "ssl" else smtplib.SMTP
    with smtp_class(cfg["MAIL_SERVER"], int(cfg["MAIL_PORT"]), timeout=30) as smtp:
        if security == "starttls":
            smtp.starttls()
        if cfg["MAIL_USERNAME"]:
            smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
        smtp.send_message(msg)
