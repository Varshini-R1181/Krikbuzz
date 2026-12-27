from email.message import EmailMessage
import smtplib
import ssl

from app.config import Settings

IMPLICIT_TLS_PORT = 465


class MailDeliveryError(RuntimeError):
    pass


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
            message["Subject"] = "Krikbuzz password reset"
            message["From"] = self.settings.smtp_from
            message["To"] = recipient
            message.set_content(
                "Use this one-time password reset token within 30 minutes:\n\n"
                f"{token}\n\n"
                "If you did not request a password reset, you can ignore this email."
            )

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
