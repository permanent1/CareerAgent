import json
import logging
import smtplib
import ssl
from email.message import EmailMessage

from email_validator import validate_email

from app.core.config import Settings

logger = logging.getLogger("careeragent.mail")


def send_mail(settings: Settings, recipient: str, purpose: str, url: str) -> None:
    subject = "验证 CareerAgent 邮箱" if purpose == "email_verify" else "重置 CareerAgent 密码"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from
    address = validate_email(recipient, check_deliverability=False)
    message["To"] = f"{address.local_part}@{address.ascii_domain}"
    message.set_content(f"{subject}\n\n打开以下链接继续：\n{url}\n\n若非本人操作，可忽略此邮件。")

    assert settings.smtp_host is not None
    context = ssl.create_default_context()
    try:
        connection = (
            smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=5, context=context)
            if settings.smtp_security == "tls"
            else smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5)
        )
        with connection:
            if settings.smtp_security == "starttls":
                connection.starttls(context=context)
            if settings.smtp_user and settings.smtp_password:
                connection.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            connection.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning(
            json.dumps(
                {
                    "event": "auth.email_delivery_failed",
                    "purpose": purpose,
                    "error_type": type(exc).__name__,
                }
            )
        )
