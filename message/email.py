import os
import ssl
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv # pyright: ignore[reportMissingImports]

load_dotenv()

smtp_server = os.environ["EMAIL_SMTP"]
smtp_login = os.environ["EMAIL_NAME"]
smtp_password = os.environ["EMAIL_PASSWORD"]
smtp_port = int(os.environ["EMAIL_PORT"])


def register_email(register_mail: str, code):
    mail = EmailMessage()
    mail["From"] = smtp_login
    mail["To"] = register_mail
    mail["Subject"] = "Rejestracja konta"

    mail.set_content(
        "Dziękujemy za rejestrację!\n"
        f"Twój kod aktywacyjny: {code}"
    )

    context = ssl.create_default_context()
    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(
                smtp_server,
                smtp_port,
                context=context,
                timeout=30,
            ) as smtp:
                smtp.login(smtp_login, smtp_password)
                smtp.send_message(mail)

        elif smtp_port == 587:
            with smtplib.SMTP(
                smtp_server,
                smtp_port,
                timeout=30,
            ) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(smtp_login, smtp_password)
                smtp.send_message(mail)

        else:
            raise ValueError(
                f"Nieobsługiwany port SMTP: {smtp_port}. Użyj 465 lub 587."
            )

    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            f"SMTP odrzucił logowanie (kod {exc.smtp_code}). "
            "Sprawdź EMAIL_NAME, EMAIL_PASSWORD, hasło aplikacji "
            "oraz dostęp SMTP dla konta."
        ) from exc

    except smtplib.SMTPRecipientsRefused as exc:
        raise RuntimeError(
            "Serwer SMTP odrzucił adres odbiorcy."
        ) from exc

    except smtplib.SMTPSenderRefused as exc:
        raise RuntimeError(
            f"Serwer SMTP odrzucił nadawcę (kod {exc.smtp_code}). "
            "Sprawdź adres From i uprawnienia konta."
        ) from exc

    except smtplib.SMTPDataError as exc:
        raise RuntimeError(
            f"Serwer SMTP odrzucił wiadomość (kod {exc.smtp_code})."
        ) from exc

    except ssl.SSLError as exc:
        raise RuntimeError(
            "Błąd TLS lub certyfikatu serwera SMTP. "
            "Sprawdź host i port."
        ) from exc

    except TimeoutError as exc:
        raise RuntimeError(
            f"Przekroczono czas oczekiwania na SMTP "
            f"{smtp_server}:{smtp_port}."
        ) from exc

    except smtplib.SMTPException as exc:
        raise RuntimeError(
            f"Błąd protokołu SMTP: {type(exc).__name__}: {exc}"
        ) from exc

    except OSError as exc:
        raise RuntimeError(
            f"Błąd sieci podczas komunikacji z SMTP "
            f"{smtp_server}:{smtp_port}: {exc}"
        ) from exc
def reset_password_email(register_mail: str, code):
    mail = EmailMessage()
    mail["From"] = smtp_login
    mail["To"] = register_mail
    mail["Subject"] = "Reset hasła"
    mail.set_content(
        "Otrzymałeś/aś prośbę o zresetowanie hasła.\n"
        f"Twój kod do zresetowania hasła: {code}"
    )

    context = ssl.create_default_context()
    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(
                smtp_server,
                smtp_port,
                context=context,
                timeout=30,
            ) as smtp:
                smtp.login(smtp_login, smtp_password)
                smtp.send_message(mail)

        elif smtp_port == 587:
            with smtplib.SMTP(
                smtp_server,
                smtp_port,
                timeout=30,
            ) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(smtp_login, smtp_password)
                smtp.send_message(mail)

        else:
            raise ValueError(
                f"Nieobsługiwany port SMTP: {smtp_port}. Użyj 465 lub 587."
            )

    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            f"SMTP odrzucił logowanie (kod {exc.smtp_code}). "
            "Sprawdź EMAIL_NAME, EMAIL_PASSWORD, hasło aplikacji "
            "oraz dostęp SMTP dla konta."
        ) from exc

    except smtplib.SMTPRecipientsRefused as exc:
        raise RuntimeError(
            "Serwer SMTP odrzucił adres odbiorcy."
        ) from exc

    except smtplib.SMTPSenderRefused as exc:
        raise RuntimeError(
            f"Serwer SMTP odrzucił nadawcę (kod {exc.smtp_code}). "
            "Sprawdź adres From i uprawnienia konta."
        ) from exc

    except smtplib.SMTPDataError as exc:
        raise RuntimeError(
            f"Serwer SMTP odrzucił wiadomość (kod {exc.smtp_code})."
        ) from exc

    except ssl.SSLError as exc:
        raise RuntimeError(
            "Błąd TLS lub certyfikatu serwera SMTP. "
            "Sprawdź host i port."
        ) from exc

    except TimeoutError as exc:
        raise RuntimeError(
            f"Przekroczono czas oczekiwania na SMTP "
            f"{smtp_server}:{smtp_port}."
        ) from exc

    except smtplib.SMTPException as exc:
        raise RuntimeError(
            f"Błąd protokołu SMTP: {type(exc).__name__}: {exc}"
        ) from exc

    except OSError as exc:
        raise RuntimeError(
            f"Błąd sieci podczas komunikacji z SMTP "
            f"{smtp_server}:{smtp_port}: {exc}"
        ) from exc