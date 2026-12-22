"""Połączenia WebSocket czatu i rozsyłanie zdarzeń.

Gniazdo służy tylko do odbierania: wiadomości wysyła się przez REST (chat/router.py), więc
zdarzenie jest zawsze skutkiem czegoś, co już jest w bazie. Zgubione zdarzenie nie gubi
wiadomości — po ponownym połączeniu aplikacja dociąga brakujące przez `?after=`.

Rejestr połączeń jest w pamięci procesu, tak jak limiter w auth/rate_limit.py: przy kilku
workerach zdarzenia muszą iść przez wspólny kanał (np. Redis pub/sub).
"""
import asyncio
import json
import logging
import threading
from collections import defaultdict

import anyio  # type: ignore
from fastapi import HTTPException, WebSocket, WebSocketDisconnect  # type: ignore
from fastapi.encoders import jsonable_encoder  # type: ignore
from fastapi.security import HTTPAuthorizationCredentials  # type: ignore

import db
from auth.session import ALLOWED_STATES, get_current_user

log = logging.getLogger(__name__)

AUTH_TIMEOUT_SECONDS = 10
SESSION_CHECK_SECONDS = 60
MAX_CONNECTIONS_PER_USER = 10
QUEUE_SIZE = 100

# Kody zamknięcia dla aplikacji (4000–4999 to zakres na własne kody).
CLOSE_UNAUTHORIZED = 4401  # odśwież token i połącz się ponownie
CLOSE_FORBIDDEN = 4403     # konto bez dostępu; nie łącz się ponownie
CLOSE_TOO_MANY = 4429      # za dużo połączeń albo zbyt wolny odbiór


class Connection:
    def __init__(self, user_id: str, session_id: str):
        self.user_id, self.session_id = user_id, session_id
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue = asyncio.Queue()

    def _put(self, item):
        # Klient, który nie odbiera, nie może zapychać pamięci serwera.
        if isinstance(item, str) and self._queue.qsize() >= QUEUE_SIZE:
            item = CLOSE_TOO_MANY
        self._queue.put_nowait(item)

    def push(self, item: str | int):
        """Tekst do wysłania albo kod zamknięcia. Można wołać z dowolnego wątku."""
        try:
            self._loop.call_soon_threadsafe(self._put, item)
        except RuntimeError:
            pass  # pętla już zamknięta, połączenie i tak znika

    async def write_to(self, websocket: WebSocket):
        while True:
            item = await self._queue.get()
            if isinstance(item, int):
                await websocket.close(item)
                return
            await websocket.send_text(item)


_connections: dict[str, set[Connection]] = defaultdict(set)
_lock = threading.Lock()


def _add(connection: Connection) -> bool:
    with _lock:
        if len(_connections[connection.user_id]) >= MAX_CONNECTIONS_PER_USER:
            return False
        _connections[connection.user_id].add(connection)
        return True


def _remove(connection: Connection):
    with _lock:
        _connections[connection.user_id].discard(connection)
        if not _connections[connection.user_id]:
            del _connections[connection.user_id]


def _active_sessions(session_ids: set[str]) -> set[str]:
    """Te same warunki co get_current_user, ale bez ważności access tokenu: połączenie żyje dłużej niż 15 min."""
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT s.id FROM sessions s JOIN users u ON u.id = s.user_id "
            f"WHERE s.id IN ({', '.join(['%s'] * len(session_ids))}) AND s.revoked_at IS NULL "
            "AND s.expires_at > UTC_TIMESTAMP(3) AND u.is_active = 1 AND u.is_banned = 0 "
            f"AND u.state IN ({', '.join(['%s'] * len(ALLOWED_STATES))})",
            (*session_ids, *ALLOWED_STATES),
        )
        return {row[0] for row in cursor.fetchall()}


def publish(events: dict[str, dict]):
    """Wysyła zdarzenia {user_id: zdarzenie} na wszystkie urządzenia tych osób.

    Sesje są sprawdzane przed wysłaniem, więc po wylogowaniu albo banie nic już nie wycieknie.
    Błąd tylko logujemy: wiadomość jest już zapisana.
    """
    with _lock:
        targets = [c for user_id in events for c in _connections.get(user_id, ())]
    if not targets:
        return
    try:
        active = _active_sessions({c.session_id for c in targets})
        texts = {user_id: json.dumps(jsonable_encoder(event), ensure_ascii=False) for user_id, event in events.items()}
        for connection in targets:
            connection.push(texts[connection.user_id] if connection.session_id in active else CLOSE_UNAUTHORIZED)
    except Exception:
        log.exception("Nie udało się rozesłać zdarzenia czatu")


async def _authenticate(websocket: WebSocket) -> dict | None:
    """Pierwsza ramka: {"type": "auth", "token": access_token}. Nie w adresie, bo adresy trafiają do logów."""
    try:
        data = json.loads(await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_SECONDS))
        if data["type"] != "auth" or not isinstance(data["token"], str):
            raise ValueError
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=data["token"])
        return await asyncio.to_thread(get_current_user, credentials)
    except HTTPException as exc:
        await websocket.close(CLOSE_FORBIDDEN if exc.status_code == 403 else CLOSE_UNAUTHORIZED)
    except (TimeoutError, ValueError, KeyError, TypeError):
        await websocket.close(CLOSE_UNAUTHORIZED)
    return None


async def _read(websocket: WebSocket, connection: Connection):
    while True:
        # Jedyna ramka od klienta po zalogowaniu; pozwala aplikacji wykryć martwe połączenie.
        if await websocket.receive_text() == '{"type":"ping"}':
            connection.push('{"type":"pong"}')


async def _watch_session(connection: Connection):
    while True:
        await asyncio.sleep(SESSION_CHECK_SECONDS)
        try:
            active = await asyncio.to_thread(_active_sessions, {connection.session_id})
        except Exception:
            log.exception("Nie udało się sprawdzić sesji połączenia czatu")
            continue
        if not active:
            connection.push(CLOSE_UNAUTHORIZED)
            return


async def serve(websocket: WebSocket):
    await websocket.accept()
    connection = None
    try:
        user = await _authenticate(websocket)
        if user is None:
            return
        candidate = Connection(user["user_id"], user["session_id"])
        if not _add(candidate):
            await websocket.close(CLOSE_TOO_MANY)
            return
        connection = candidate
        connection.push('{"type":"ready"}')

        async with anyio.create_task_group() as tasks:
            async def run(function, *args):
                # Koniec odbierania albo wysyłania kończy całe połączenie.
                try:
                    await function(*args)
                except (WebSocketDisconnect, RuntimeError, KeyError):
                    pass  # rozłączenie, zapis do zamkniętego gniazda albo ramka binarna
                tasks.cancel_scope.cancel()

            tasks.start_soon(run, _read, websocket, connection)
            tasks.start_soon(run, connection.write_to, websocket)
            tasks.start_soon(_watch_session, connection)
    except WebSocketDisconnect:
        pass
    finally:
        if connection is not None:
            _remove(connection)
