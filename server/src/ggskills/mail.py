"""Email through any SMTP server (Amazon SES, Resend, Google Workspace): only sign-in codes are sent."""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from ggskills.config import Settings

TIMEOUT_S = 15


class Mailer(Protocol):
    async def send_code(self, to: str, code: str) -> None:
        """Raises OSError or smtplib.SMTPException when it can't be sent."""
        ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send_code(self, to: str, code: str) -> None:
        message = EmailMessage()
        message["Subject"] = f"{code} is your GG Skills code"
        message["From"] = self.settings.email_from
        message["To"] = to
        message.set_content(
            f"{code}\n\nEnter this code in GG Skills to sign in. It works for 10 minutes.\n\n"
            "If you didn't ask for it, you can ignore this email.\n"
        )
        await asyncio.to_thread(self._send, message)

    def _send(self, message: EmailMessage) -> None:
        s, context = self.settings, ssl.create_default_context()
        if s.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=TIMEOUT_S, context=context)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT_S)
        with server:
            if s.smtp_port != 465:
                server.starttls(context=context)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
            server.send_message(message)
