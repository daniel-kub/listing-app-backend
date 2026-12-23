"""Tokeny FCM telefonów. Token należy do sesji, więc wylogowanie, ban i reset hasła od razu wyłączają powiadomienia."""
from typing import Annotated

from pydantic import BaseModel, StringConstraints  # type: ignore

import db
from auth.session import ALLOWED_STATES


class PushTokenData(BaseModel):
    token: Annotated[str, StringConstraints(max_length=512, pattern=r"^[\x21-\x7e]+$")]


def save_push_token(session_id: str, token: str):
    with db.cursor() as cursor:
        # REPLACE usuwa też wiersz innej sesji z tym tokenem: po zmianie konta na telefonie
        # powiadomienia poprzedniej osoby nie mogą już na niego przychodzić.
        cursor.execute("REPLACE INTO push_tokens (session_id, token) VALUES (%s, %s)", (session_id, token))


def remove_push_token(session_id: str):
    with db.cursor() as cursor:
        cursor.execute("DELETE FROM push_tokens WHERE session_id = %s", (session_id,))


def forget_token(token: str):
    """FCM zgłosił, że token już nie istnieje (np. aplikację odinstalowano)."""
    with db.cursor() as cursor:
        cursor.execute("DELETE FROM push_tokens WHERE token = %s", (token,))


def active_tokens(user_id: str) -> list[str]:
    """Te same warunki co get_current_user."""
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT t.token FROM push_tokens t JOIN sessions s ON s.id = t.session_id JOIN users u ON u.id = s.user_id "
            "WHERE s.user_id = %s AND s.revoked_at IS NULL AND s.expires_at > UTC_TIMESTAMP(3) "
            f"AND u.is_active = 1 AND u.is_banned = 0 AND u.state IN ({', '.join(['%s'] * len(ALLOWED_STATES))})",
            (user_id, *ALLOWED_STATES),
        )
        return [row[0] for row in cursor.fetchall()]
