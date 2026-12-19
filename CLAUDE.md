# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

FastAPI backend (Python) for a listing app. Currently only auth and user/session endpoints exist. Backed by MySQL via `mysql-connector-python`. User-facing messages (HTTP `detail`, emails) and many code comments are in **Polish** — keep new user-facing strings in Polish.

With communication with programmer use polish language

## Commands

```sh
source .venv/bin/activate
pip install -r requirements.txt

# Local MySQL (port 127.0.0.1:3306, db listing_app, user app / password)
docker compose -f db-docker/docker-compose.yml up -d mysql
docker compose -f db-docker/docker-compose.yml stop mysql

# Run API with reload
fastapi dev main.py        # or: uvicorn main:app --reload
```

There are no tests, linter, or formatter configured.

## Configuration

All config comes from `.env` (loaded by `load_dotenv()` in `db.py` and `message/email.py`). Modules read `os.environ[...]` at **import time**, so a missing variable crashes startup. Required: `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_DB`, `EMAIL_SMTP`, `EMAIL_NAME`, `EMAIL_PASSWORD`, `EMAIL_PORT` (465 = SSL, 587 = STARTTLS; others rejected), `OTP_SECRET`, `JWT_SECRET`, `GOOGLE_CLIENT_IDS` (comma-separated). `.env.example` is missing the last two.

`auth/*` modules rely on `db` being imported before they read env vars (that's what triggers `load_dotenv`) — keep `import db` above env reads or add `load_dotenv()` explicitly.

## Architecture

- `main.py` — the only place routes are declared. Endpoints are thin wrappers that pull request data (user-agent, client IP, `BackgroundTasks`) and delegate to plain functions in the feature modules. Feature modules raise `HTTPException` directly.
- `db.py` — shared `MySQLConnectionPool` (size 5, `autocommit=True`) guarded by a semaphore. Always access the DB via `with db.cursor(transaction=..., dictionary=...) as cursor:`. `transaction=True` gives explicit commit/rollback; without it each statement autocommits. `dictionary=True` returns rows as dicts (OTP code relies on this; most other code uses tuples).
- `auth/session.py` — session model:
  - Login (password or Google) calls `create_session`, which inserts a row in `sessions` storing the **SHA-256 hash** of an opaque refresh token (30 days), and returns a short-lived HS256 JWT access token (15 min) with `sub`=user id and `sid`=session id.
  - `refresh` rotates the refresh token (stores old hash in `prev_token_hash`). The refresh token is sent as the `refresh-token` HTTP header to `/api/auth/session_token`.
  - `get_current_user` is the FastAPI dependency for protected routes: verifies the JWT signature only, **no DB lookup** — revoked sessions stay valid until the access token expires.
- `auth/otp.py` — 6-digit OTP codes stored as HMAC-SHA256(`OTP_SECRET`, `user_id:purpose:code`), 10-minute expiry, max 5 attempts, one active code per (user, purpose). Purposes used in code: `"register"` and `"reset_password"` (the comment in `schema.sql` lists different names — code is authoritative). Verification locks the user and OTP rows with `SELECT ... FOR UPDATE` inside a transaction. Emails are sent after the transaction via `BackgroundTasks`.
- `auth/register.py` — creates user + OTP in one transaction; duplicate email (MySQL errno 1062) is mapped to 409 (verified) or 401 (unverified).
- `auth/login.py` — password login; requires verified email and `is_active`; accounts with `password_hash IS NULL` are OAuth-only. Contains a leftover duplicate of `hash_otp` that is unused.
- `auth/google.py` — verifies a Google ID token against `GOOGLE_CLIENT_IDS`, links via `oauth_accounts`; if the email already belongs to a non-Google account it returns 409 instead of linking.
- `message/email.py` — synchronous `smtplib` senders (`register_email`, `reset_password_email`), run as background tasks.
- `user/me.py` — `/api/me` and `/api/user/devices` (lists the user's sessions, flagging the current one).

## Database

`schema.sql` is the schema (tables `users`, `oauth_accounts`, `otp_codes`, `sessions`; UUID `CHAR(36)` ids; `DATETIME(3)` in UTC — use `UTC_TIMESTAMP(3)` or naive UTC datetimes). It is auto-imported only when the `mysql_data` Docker volume is first created; schema changes require recreating the volume or migrating manually. Some queries qualify tables as `listing_app.<table>`, others don't — the code assumes the DB name is `listing_app`.

Known stale bits in `db-docker/`: the README mentions `listing.sql` and `psycopg` (actual: `schema.sql` and `mysql-connector`), and the compose healthcheck queries a non-existent `refresh_tokens` table, so `up --wait` will not report healthy.
