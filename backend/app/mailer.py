from email.message import EmailMessage
import smtplib
import ssl

from app.config import Settings


class MailDeliveryError(RuntimeError):
    pass


class SMTPMailer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        settings = self.settings
        has_username = bool(settings.smtp_username)
        has_password = bool(settings.smtp_password)
        return (
            bool(settings.smtp_host)
            and bool(settings.smtp_from)
            and 1 <= settings.smtp_port <= 65535
            and has_username == has_password
        )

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

            with smtplib.SMTP(
                self.settings.smtp_host,
                self.settings.smtp_port,
                timeout=self.settings.smtp_timeout_seconds,
            ) as connection:
                connection.ehlo()
                connection.starttls(context=ssl.create_default_context())
                connection.ehlo()
                if self.settings.smtp_username:
                    connection.login(
                        self.settings.smtp_username, self.settings.smtp_password
                    )
                connection.send_message(message)
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            raise MailDeliveryError("Password reset email delivery failed.") from exc
