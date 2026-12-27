from email.message import EmailMessage
from email.utils import parseaddr
import smtplib
import ssl

import httpx

from app.config import Settings

IMPLICIT_TLS_PORT = 465
RESET_EMAIL_SUBJECT = "Krikbuzz password reset"
BREVO_SEND_EMAIL_URL = "https://api.brevo.com/v3/smtp/email"


class MailDeliveryError(RuntimeError):
    pass


def build_reset_email_body(token: str) -> str:
    return (
        "Use this one-time password reset token within 30 minutes:\n\n"
        f"{token}\n\n"
        "If you did not request a password reset, you can ignore this email."
    )


class BrevoMailer:
    """Sends password-reset emails over HTTPS port 443 via Brevo's API (Render Free safe)."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport

    @property
    def _sender(self) -> tuple[str, str]:
        raw_from = self.settings.brevo_from or self.settings.smtp_from
        parsed_name, parsed_email = parseaddr(raw_from)
        name = parsed_name or self.settings.brevo_from_name or "Krikbuzz Live"
        return name.strip(), parsed_email.strip()

    @property
    def configuration_issues(self) -> list[str]:
        """Return names of missing or invalid Brevo settings without exposing values."""
        issues: list[str] = []
        if not self.settings.brevo_api_key:
            issues.append("BREVO_API_KEY")
        _, sender_email = self._sender
        if not sender_email or "@" not in sender_email:
            issues.append("BREVO_FROM")
        return issues

    @property
    def configured(self) -> bool:
        return not self.configuration_issues

    def send_password_reset(self, recipient: str, token: str) -> None:
        if not self.configured:
            raise MailDeliveryError("Brevo email delivery is not configured.")

        sender_name, sender_email = self._sender
        payload = {
            "sender": {"name": sender_name, "email": sender_email},
            "to": [{"email": recipient}],
            "subject": RESET_EMAIL_SUBJECT,
            "textContent": build_reset_email_body(token),
        }
        headers = {
            "api-key": self.settings.brevo_api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(
                timeout=self.settings.smtp_timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(
                    BREVO_SEND_EMAIL_URL,
                    headers=headers,
                    json=payload,
                )
            if response.status_code < 200 or response.status_code >= 300:
                raise MailDeliveryError("Password reset email delivery failed.")
        except httpx.HTTPError as exc:
            raise MailDeliveryError("Password reset email delivery failed.") from exc


class SMTPMailer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configuration_issues(self) -> list[str]:
        """Return names of missing or invalid SMTP settings without exposing values."""
        settings = self.settings
        issues: list[str] = []
        if not settings.smtp_host:
            issues.append("SMTP_HOST")
        if not settings.smtp_from:
            issues.append("SMTP_FROM")
        if not (1 <= settings.smtp_port <= 65535):
            issues.append("SMTP_PORT")
        has_username = bool(settings.smtp_username)
        has_password = bool(settings.smtp_password)
        if has_username != has_password:
            issues.append("SMTP_USERNAME/SMTP_PASSWORD pair")
        return issues

    @property
    def configured(self) -> bool:
        return not self.configuration_issues

    def send_password_reset(self, recipient: str, token: str) -> None:
        if not self.configured:
            raise MailDeliveryError("SMTP is not configured.")

        try:
            message = EmailMessage()
            message["Subject"] = RESET_EMAIL_SUBJECT
            message["From"] = self.settings.smtp_from
            message["To"] = recipient
            message.set_content(build_reset_email_body(token))

            tls_context = ssl.create_default_context()
            if self.settings.smtp_port == IMPLICIT_TLS_PORT:
                with smtplib.SMTP_SSL(
                    self.settings.smtp_host,
                    self.settings.smtp_port,
                    timeout=self.settings.smtp_timeout_seconds,
                    context=tls_context,
                ) as connection:
                    connection.ehlo()
                    if self.settings.smtp_username:
                        connection.login(
                            self.settings.smtp_username, self.settings.smtp_password
                        )
                    connection.send_message(message)
            else:
                with smtplib.SMTP(
                    self.settings.smtp_host,
                    self.settings.smtp_port,
                    timeout=self.settings.smtp_timeout_seconds,
                ) as connection:
                    connection.ehlo()
                    connection.starttls(context=tls_context)
                    connection.ehlo()
                    if self.settings.smtp_username:
                        connection.login(
                            self.settings.smtp_username, self.settings.smtp_password
                        )
                    connection.send_message(message)
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            raise MailDeliveryError("Password reset email delivery failed.") from exc


def build_password_reset_mailer(settings: Settings) -> BrevoMailer | SMTPMailer:
    """Prefer Brevo HTTPS API (works on Render Free) when BREVO_API_KEY is set."""
    if settings.brevo_api_key:
        return BrevoMailer(settings)
    return SMTPMailer(settings)
