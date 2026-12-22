"""Lista kont zewnętrznych (Google, GorkaAPI) do ekranu ustawień.

Samo podpinanie: Google w auth/google.py (link_google, unlink_google), GorkaAPI w auth/gorkaapi.py
(start_verify i complete_verify).
"""
import db
from auth.google import PROVIDER as GOOGLE, can_unlink_google
from auth.gorkaapi import PROVIDER as GORKAAPI

PROVIDERS = (GOOGLE, GORKAAPI)  # kolejność na ekranie ustawień


def linked_accounts(user_id: str) -> dict:
    with db.cursor() as cursor:
        cursor.execute("SELECT password_hash IS NOT NULL FROM users WHERE id = %s", (user_id,))
        (has_password,) = cursor.fetchone()
        cursor.execute(
            "SELECT provider, provider_email, created_at FROM oauth_accounts WHERE user_id = %s", (user_id,)
        )
        linked = {provider: (email, created_at) for provider, email, created_at in cursor.fetchall()}

    accounts = []
    for provider in PROVIDERS:
        email, linked_at = linked.get(provider, (None, None))
        accounts.append({
            "provider": provider,
            "is_linked": provider in linked,
            # GorkaAPI nigdy nie da się odpiąć, patrz unlink_google.
            "can_unlink": provider == GOOGLE and can_unlink_google(bool(has_password), linked),
            "email": email,
            "linked_at": linked_at,
        })
    return {"has_password": bool(has_password), "accounts": accounts}
