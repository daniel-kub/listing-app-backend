"""Okresowe sprzątanie bazy z wygasłych sesji i starych kodów OTP."""
import asyncio
import logging

import db

log = logging.getLogger(__name__)

CLEANUP_INTERVAL_SECONDS = 60 * 60
# Wylogowane/wygasłe sesje zostają jeszcze miesiąc, żeby było je widać na liście urządzeń.
SESSION_RETENTION_DAYS = 30
OTP_RETENTION_DAYS = 1


def cleanup_expired() -> tuple[int, int, int]:
    with db.cursor() as cursor:
        cursor.execute(
            "DELETE FROM sessions "
            "WHERE expires_at < UTC_TIMESTAMP(3) - INTERVAL %s DAY "
            "OR revoked_at < UTC_TIMESTAMP(3) - INTERVAL %s DAY",
            (SESSION_RETENTION_DAYS, SESSION_RETENTION_DAYS),
        )
        sessions = cursor.rowcount
        cursor.execute(
            "DELETE FROM otp_codes WHERE created_at < UTC_TIMESTAMP(3) - INTERVAL %s DAY",
            (OTP_RETENTION_DAYS,),
        )
        otps = cursor.rowcount
        cursor.execute(
            "DELETE FROM oauth_login_requests WHERE created_at < UTC_TIMESTAMP(3) - INTERVAL %s DAY",
            (OTP_RETENTION_DAYS,),
        )
        logins = cursor.rowcount
    return sessions, otps, logins


async def cleanup_loop():
    while True:
        try:
            sessions, otps, logins = await asyncio.to_thread(cleanup_expired)
            if sessions or otps or logins:
                log.info("Sprzątanie: usunięto %s sesji, %s kodów OTP i %s prób logowania OAuth",
                         sessions, otps, logins)
        except Exception:
            log.exception("Sprzątanie bazy nie powiodło się")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
