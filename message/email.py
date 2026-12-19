import smtplib
import ssl
from email.message import EmailMessage

import config


def register_email(to: str, code: str):
    _send(
        to,
        "Rejestracja konta",
        "Dziękujemy za rejestrację!\n"
        f"Twój kod aktywacyjny: {code}",
    )


def reset_password_email(to: str, code: str):
    _send(
        to,
        "Reset hasła",
        "Otrzymałeś/aś prośbę o zresetowanie hasła.\n"
        f"Twój kod do zresetowania hasła: {code}",
    )


def _send(to: str, subject: str, body: str):
    mail = EmailMessage()
    mail["From"] = config.EMAIL_NAME
    mail["To"] = to
    mail["Subject"] = subject
    mail.set_content(body)

    server, port = config.EMAIL_SMTP, config.EMAIL_PORT
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(server, port, context=context, timeout=30) as smtp:
                smtp.login(config.EMAIL_NAME, config.EMAIL_PASSWORD)
                smtp.send_message(mail)
        elif port == 587:
            with smtplib.SMTP(server, port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(config.EMAIL_NAME, config.EMAIL_PASSWORD)
                smtp.send_message(mail)
        else:
            raise ValueError(f"Nieobsługiwany port SMTP: {port}. Użyj 465 lub 587.")

    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            f"SMTP odrzucił logowanie (kod {exc.smtp_code}). "
            "Sprawdź EMAIL_NAME, EMAIL_PASSWORD, hasło aplikacji oraz dostęp SMTP dla konta."
        ) from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise RuntimeError("Serwer SMTP odrzucił adres odbiorcy.") from exc
    except smtplib.SMTPSenderRefused as exc:
        raise RuntimeError(
            f"Serwer SMTP odrzucił nadawcę (kod {exc.smtp_code}). "
            "Sprawdź adres From i uprawnienia konta."
        ) from exc
    except smtplib.SMTPDataError as exc:
        raise RuntimeError(f"Serwer SMTP odrzucił wiadomość (kod {exc.smtp_code}).") from exc
    except ssl.SSLError as exc:
        raise RuntimeError("Błąd TLS lub certyfikatu serwera SMTP. Sprawdź host i port.") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"Przekroczono czas oczekiwania na SMTP {server}:{port}.") from exc
    except smtplib.SMTPException as exc:
        raise RuntimeError(f"Błąd protokołu SMTP: {type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        raise RuntimeError(f"Błąd sieci podczas komunikacji z SMTP {server}:{port}: {exc}") from exc
