"""The two ways a message leaves the factory: a Google Chat space, or an email through Gmail.

Google Chat: an incoming webhook for the team's space (Space > Apps & integrations >
Webhooks). Anyone holding the URL can post to the space, so it lives only in .env.
Gmail: SMTP with an app password (Google Account > Security > App passwords). Any other
SMTP server works the same way.

Both raise AlertError. `retry`: trying this message again later could help.
`channel_broken`: the setup is wrong (password, webhook), so every message would fail.
"""

from __future__ import annotations

import json
import smtplib
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage

CHAT_HOST = "https://chat.googleapis.com/"
TIMEOUT_S = 15


class AlertError(Exception):
    def __init__(self, message: str, *, retry: bool, channel_broken: bool = False) -> None:
        super().__init__(message)
        self.retry = retry
        self.channel_broken = channel_broken


@dataclass(frozen=True)
class ChatChannel:
    webhook_url: str

    def __post_init__(self) -> None:
        if not self.webhook_url.startswith(CHAT_HOST):
            # Never send factory data anywhere else by a typo in .env.
            raise ValueError(f"GOOGLE_CHAT_WEBHOOK_URL must start with {CHAT_HOST}")

    def send(self, text: str) -> None:
        request = urllib.request.Request(
            self.webhook_url,
            data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json; charset=UTF-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                response.read()
        except urllib.error.HTTPError as exc:
            # 429 and 5xx pass. 401/403/404: the webhook was deleted or the space is gone.
            # The URL holds the webhook's key, so it never goes into the error.
            raise AlertError(
                f"Google Chat said {exc.code} {exc.reason}",
                retry=exc.code == 429 or exc.code >= 500,
                channel_broken=exc.code in (401, 403, 404),
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise AlertError(f"Could not reach Google Chat: {reason}", retry=True) from None


@dataclass(frozen=True)
class EmailChannel:
    host: str
    port: int
    user: str
    password: str
    sender: str

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        try:
            msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        except ValueError:  # a line break in an address or subject (header injection)
            raise AlertError(f"Not a valid email address or subject: {to!r}", retry=False) from None
        msg.set_content(body)
        try:
            context = ssl.create_default_context()
            if self.port == 465:
                server: smtplib.SMTP = smtplib.SMTP_SSL(self.host, self.port, timeout=TIMEOUT_S, context=context)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=TIMEOUT_S)
            with server:
                if self.port != 465:
                    server.starttls(context=context)
                server.login(self.user, self.password)
                server.send_message(msg)
        except smtplib.SMTPAuthenticationError:
            raise AlertError(
                "The email server refused the login: check SMTP_USER and SMTP_PASSWORD",
                retry=False,
                channel_broken=True,
            ) from None
        except smtplib.SMTPRecipientsRefused:
            raise AlertError(f"The email server refused the address {to}", retry=False) from None
        except (smtplib.SMTPException, TimeoutError, OSError) as exc:
            raise AlertError(f"Could not send the email: {exc}", retry=True) from None
