"""Powiadomienia push o wiadomościach przez Firebase Cloud Messaging (HTTP v1).

Wysyłka idzie w osobnych wątkach, już po zapisaniu wiadomości: wolny albo niedostępny FCM nie może
opóźnić ani zepsuć czatu. Bez `FCM_SERVICE_ACCOUNT` powiadomienia są wyłączone.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from google.auth.transport.requests import AuthorizedSession  # type: ignore
from google.oauth2 import service_account  # type: ignore

import config
import db
from push.tokens import active_tokens, forget_token

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
CHANNEL_ID = "messages"  # kanał Androida zakładany przez aplikację
BODY_MAX = 200           # cały ładunek FCM może mieć najwyżej 4 KB
TIMEOUT_SECONDS = 10

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fcm")


def notify_message(recipient_id: str, message: dict):
    """`message` to wiersz z chat/conversations.py. Nie czeka na wysłanie i nigdy nie rzuca wyjątku."""
    if config.FCM_SERVICE_ACCOUNT is None:
        return
    try:
        _executor.submit(_notify, recipient_id, message)
    except RuntimeError:
        pass  # serwer właśnie się zamyka


def _notify(recipient_id: str, message: dict):
    try:
        tokens = active_tokens(recipient_id)
        if not tokens:
            return
        with db.cursor() as cursor:
            cursor.execute("SELECT username FROM profiles WHERE id = %s", (message["sender_id"],))
            row = cursor.fetchone()
        title = (row and row[0]) or "Użytkownik"
        for token in tokens:
            try:
                if not _send(_payload(token, title, message)):
                    forget_token(token)
            except Exception:
                log.exception("Nie udało się wysłać powiadomienia push")
    except Exception:
        log.exception("Nie udało się przygotować powiadomienia push")


def _preview(message: dict) -> str:
    text = " ".join(message["body"].split())
    if len(text) > BODY_MAX:
        text = text[:BODY_MAX - 1] + "…"
    if message["image_file_name"]:
        return f"Zdjęcie: {text}" if text else "Zdjęcie"
    return text


def _payload(token: str, title: str, message: dict) -> dict:
    return {
        "message": {
            "token": token,
            "notification": {"title": title, "body": _preview(message)},
            # FCM przyjmuje w `data` tylko teksty.
            "data": {
                "type": "message",
                "conversation_id": message["conversation_id"],
                "message_id": str(message["id"]),
                # expo-notifications bierze stąd identyfikator, gdy samo pokazuje powiadomienie.
                "tag": message["conversation_id"],
            },
            "android": {
                "priority": "high",
                # `tag`: nowsza wiadomość zastępuje powiadomienie z tej samej rozmowy.
                "notification": {"channel_id": CHANNEL_ID, "tag": message["conversation_id"]},
            },
        }
    }


@lru_cache(maxsize=1)
def _credentials():
    return service_account.Credentials.from_service_account_info(config.FCM_SERVICE_ACCOUNT, scopes=[SCOPE])


def _send(payload: dict) -> bool:
    """`False` = token już nie istnieje i trzeba go usunąć."""
    with AuthorizedSession(_credentials()) as session:
        response = session.post(
            f"https://fcm.googleapis.com/v1/projects/{config.FCM_SERVICE_ACCOUNT['project_id']}/messages:send",
            json=payload, timeout=TIMEOUT_SECONDS,
        )
    if response.ok:
        return True
    try:
        details = response.json()["error"].get("details", [])
        unregistered = any(detail.get("errorCode") == "UNREGISTERED" for detail in details)
    except (ValueError, KeyError, TypeError, AttributeError):
        unregistered = False
    if not unregistered:
        # Bez treści odpowiedzi i ładunku: mogą zawierać token albo wiadomość.
        log.error("FCM odrzucił powiadomienie: HTTP %s", response.status_code)
    return not unregistered
