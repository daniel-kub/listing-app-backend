import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import requests

import config

APP_NAME = "Listing App"  # nazwa w nagłówku maila i jako nadawca

# Kolory i czcionki inline: klienci poczty (Gmail, Outlook) wycinają <style> i zewnętrzny CSS.
_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_ACCENT = "#4f46e5"
_TEXT = "#1f2937"
_MUTED = "#6b7280"


def register_email(to: str, code: str, ttl_minutes: int):
    _send_code_email(
        to,
        subject=f"Twój kod aktywacyjny: {code}",
        title="Potwierdź swój adres e-mail",
        intro=f"Dziękujemy za rejestrację w {APP_NAME}! Wpisz poniższy kod w aplikacji, "
              "aby aktywować konto.",
        code=code,
        ttl_minutes=ttl_minutes,
        footer="Jeśli to nie Ty zakładałeś(-aś) konto, po prostu zignoruj tę wiadomość.",
    )


def reset_password_email(to: str, code: str, ttl_minutes: int):
    _send_code_email(
        to,
        subject=f"Kod do resetu hasła: {code}",
        title="Reset hasła",
        intro="Otrzymaliśmy prośbę o zresetowanie hasła do konta powiązanego z tym adresem. "
              "Wpisz poniższy kod w aplikacji, aby ustawić nowe hasło.",
        code=code,
        ttl_minutes=ttl_minutes,
        footer="Jeśli to nie Ty prosiłeś(-aś) o reset, zignoruj tę wiadomość — "
               "Twoje hasło pozostanie bez zmian. Nikomu nie przekazuj tego kodu.",
    )


def delete_account_email(to: str, code: str, ttl_minutes: int):
    _send_code_email(
        to,
        subject=f"Kod do usunięcia konta: {code}",
        title="Usunięcie konta",
        intro=f"Otrzymaliśmy prośbę o usunięcie Twojego konta w {APP_NAME}. Wpisz poniższy kod w aplikacji, "
              "aby trwale usunąć konto razem z ogłoszeniami, zdjęciami i rozmowami. Tego nie da się cofnąć.",
        code=code,
        ttl_minutes=ttl_minutes,
        footer="Jeśli to nie Ty, nie podawaj nikomu tego kodu i zmień hasło: ktoś może mieć dostęp do Twojego konta.",
    )


def account_deleted_email(to: str):
    title = "Twoje konto zostało usunięte"
    intro = (f"Twoje konto w {APP_NAME} zostało trwale usunięte razem z profilem, ogłoszeniami, "
             "zdjęciami i rozmowami.")
    footer = "Jeśli zechcesz wrócić, możesz w każdej chwili założyć nowe konto na ten sam adres."
    text = f"{title}\n\n{intro}\n\n{footer}\n\n— Zespół {APP_NAME}\n"
    _send(to, title, text, _render_html(title, intro, footer, preview=title))


def account_created_email(to: str):
    """Konto założone przez administratora: bez hasła, właściciel ustawia je przez reset hasła."""
    title = "Twoje konto jest gotowe"
    intro = (f"Administrator założył dla Ciebie konto w {APP_NAME}. Aby ustawić hasło, otwórz aplikację, "
             "wybierz reset hasła i podaj ten adres e-mail. Wyślemy Ci kod potwierdzający.")
    footer = "Jeśli nie spodziewałeś(-aś) się tego konta, po prostu zignoruj tę wiadomość."
    text = f"{title}\n\n{intro}\n\n{footer}\n\n— Zespół {APP_NAME}\n"
    _send(to, title, text, _render_html(title, intro, footer, preview=title))


def account_linked_email(to: str, provider_name: str, provider_email: str | None, what_to_do: str):
    """Ostrzeżenie dla właściciela: nowe konto zewnętrzne pozwala się logować na jego konto."""
    title = f"Podpięto konto {provider_name}"
    account = f"konto {provider_name} ({provider_email})" if provider_email else f"konto {provider_name}"
    intro = f"Do Twojego konta w {APP_NAME} podpięto {account}. Od teraz można się nim logować."
    footer = f"Jeśli to Ty, nie musisz nic robić. Jeśli nie, {what_to_do}"
    text = f"{title}\n\n{intro}\n\n{footer}\n\n— Zespół {APP_NAME}\n"
    _send(to, title, text, _render_html(title, intro, footer, preview=title))


def _send_code_email(to: str, *, subject: str, title: str, intro: str, code: str,
                     ttl_minutes: int, footer: str):
    validity = f"Kod jest ważny przez {ttl_minutes} minut."
    text = f"{title}\n\n{intro}\n\nTwój kod: {code}\n{validity}\n\n{footer}\n\n— Zespół {APP_NAME}\n"
    _send(to, subject, text, _render_code_html(title, intro, code, validity, footer))


def _render_code_html(title: str, intro: str, code: str, validity: str, footer: str) -> str:
    e = html.escape
    block = f"""
      <tr><td align="center" style="padding:24px 32px;">
        <div style="display:inline-block;padding:16px 20px 16px 28px;background:#eef2ff;border:1px solid #c7d2fe;
                    border-radius:10px;font-family:'SFMono-Regular',Menlo,Consolas,monospace;
                    font-size:32px;font-weight:700;letter-spacing:8px;color:{_ACCENT};">{e(code)}</div>
        <p style="margin:12px 0 0;font-family:{_FONT};font-size:13px;color:{_MUTED};">{e(validity)}</p>
      </td></tr>"""
    return _render_html(title, intro, footer, preview=f"{title} — kod: {code}", block=block)


def _render_html(title: str, intro: str, footer: str, *, preview: str, block: str = "") -> str:
    """`block` to gotowy HTML wstawiany między wstęp a stopkę; reszta argumentów to zwykły tekst."""
    e = html.escape
    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{e(title)}</title>
</head>
<body style="margin:0;padding:0;background:#f3f4f6;">
<!-- tekst podglądu na liście wiadomości -->
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{e(preview)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#f3f4f6;">
  <tr><td align="center" style="padding:32px 16px;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0"
           style="max-width:480px;background:#ffffff;border-radius:12px;overflow:hidden;
                  box-shadow:0 1px 3px rgba(0,0,0,0.08);">
      <tr><td style="background:{_ACCENT};padding:20px 32px;font-family:{_FONT};
                     font-size:18px;font-weight:700;color:#ffffff;letter-spacing:0.3px;">
        {e(APP_NAME)}
      </td></tr>
      <tr><td style="padding:32px 32px 8px;font-family:{_FONT};color:{_TEXT};">
        <h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;font-weight:700;">{e(title)}</h1>
        <p style="margin:0;font-size:15px;line-height:1.6;color:{_TEXT};">{e(intro)}</p>
      </td></tr>{block}
      <tr><td style="padding:8px 32px 32px;font-family:{_FONT};">
        <p style="margin:0;padding-top:20px;border-top:1px solid #e5e7eb;font-size:13px;
                  line-height:1.6;color:{_MUTED};">{e(footer)}</p>
      </td></tr>
    </table>
    <p style="margin:16px 0 0;font-family:{_FONT};font-size:12px;color:#9ca3af;">
      Wiadomość wygenerowana automatycznie — prosimy na nią nie odpowiadać.
    </p>
  </td></tr>
</table>
</body>
</html>
"""


def _send(to: str, subject: str, text: str, html_body: str):
    if config.RESEND_API_KEY:
        _send_resend(to, subject, text, html_body)
    else:
        _send_smtp(to, subject, text, html_body)


def _send_resend(to: str, subject: str, text: str, html_body: str):
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"},
            json={
                "from": f"{APP_NAME} <{config.EMAIL_FROM}>",
                "to": [to],
                "subject": subject,
                "html": html_body,
                "text": text,
            },
            timeout=30,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Błąd sieci podczas komunikacji z Resend: {type(exc).__name__}: {exc}") from exc
    if not response.ok:
        # Treść błędu mówi, co poprawić (klucz, niezweryfikowana domena, limit wysyłki).
        raise RuntimeError(f"Resend odrzucił wiadomość (kod {response.status_code}): {response.text[:500]}")


def _send_smtp(to: str, subject: str, text: str, html_body: str):
    mail = EmailMessage()
    mail["From"] = formataddr((APP_NAME, config.EMAIL_FROM))
    mail["To"] = to
    mail["Subject"] = subject
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = make_msgid(domain=config.EMAIL_FROM.rpartition("@")[2] or None)
    # Wersja tekstowa dla klientów bez HTML (i lepsza ocena przez filtry antyspamowe).
    mail.set_content(text)
    mail.add_alternative(html_body, subtype="html")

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
