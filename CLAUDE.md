# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

FastAPI backend (Python) for a listing app. Currently only auth and user/session endpoints exist. Backed by MySQL via `mysql-connector-python`. User-facing messages (HTTP `detail`, emails) and many code comments are in **Polish** — keep new user-facing strings in Polish.

With communication with programmer use polish language

## Commands

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # requirements.txt lists direct deps only

# Local MySQL (port 127.0.0.1:3306, db listing_app, user app / password)
docker compose -f db-docker/docker-compose.yml up -d --wait mysql
docker compose -f db-docker/docker-compose.yml stop mysql

# Run API with reload
.venv/bin/fastapi dev main.py
```

There is no test suite, linter, or formatter in the repo. Importing `db` opens the MySQL pool immediately, so importing `main` without a reachable DB fails — use `python3 -m py_compile` for a syntax-only check.

The user develops on more than one machine: `git fetch` and compare with `origin/main` before starting larger changes.

## Configuration

All config lives in `config.py`, which calls `load_dotenv()` and reads every variable at import time (missing one → `RuntimeError` at startup). Other modules use `config.X`, never `os.environ`. Variables are listed in `.env.example`; `EMAIL_PORT` must be 465 (SSL) or 587 (STARTTLS); `JWT_SECRET` and `OTP_SECRET` must be at least 32 characters.

## Architecture

- `main.py` creates the app, includes routers and starts `maintenance.cleanup_loop` in the lifespan (hourly delete of sessions expired/revoked > 30 days and OTP rows > 1 day). Routes live in `auth/router.py` (prefix `/api/auth`) and `user/router.py` (prefix `/api/user`, every route requires login via router-level `Depends(get_current_session)` — routes for verified accounts add `get_current_user`; fixed paths like `/me` must be declared before `/{user_id}`). Endpoints that send e-mail are `POST` with a JSON body (`{"email": ...}`), never query params. Route functions are thin: they pull request data (user-agent, client IP, `BackgroundTasks`) and call plain functions in the feature modules, which raise `HTTPException` directly.
- `db.py` — shared `MySQLConnectionPool` (size 5, `autocommit=True`) guarded by a semaphore. Always use `with db.cursor(transaction=..., dictionary=...) as cursor:`. `transaction=True` gives explicit commit/rollback; otherwise each statement autocommits. `dictionary=True` returns dicts (required by everything in `auth/otp.py`, including `store_otp`); other code uses tuples. When a failed attempt must be persisted (OTP attempt counter, session revocation on token reuse), raise the `HTTPException` *after* the `with` block so the transaction commits.
- `auth/session.py`:
  - `create_session` stores the **SHA-256 hash** of an opaque refresh token (30 days) in `sessions` and returns an HS256 JWT access token (15 min) with `sub`=user id, `sid`=session id.
  - `refresh` rotates the refresh token (old hash → `prev_token_hash`). Presenting a previous token more than 30 s after rotation revokes the whole session (theft detection). The refresh token is sent in the `refresh-token` header.
  - `get_current_user` verifies the JWT **and** checks in the DB that the session is not revoked/expired and the user is active, so logout and bans take effect immediately. It also requires `users.state` in `verified`/`admin`, otherwise 403 with `detail = {"code": "ACCOUNT_NOT_CREATED" | "ACCOUNT_NOT_VERIFIED", "message": ...}` for the frontend. `get_current_session` does the same without the state check — use it for logout.
  - `revoke_session(user_id, session_id)` always filters by `user_id` — keep it that way so users cannot revoke other users' sessions.
- `auth/otp.py` — 6-digit codes stored as HMAC-SHA256(`OTP_SECRET`, `user_id:purpose:code`); purposes `register` and `reset_password`; 10 min expiry, 5 attempts, 60 s resend cooldown, max 5 codes/hour. Old codes are marked used, not deleted (they count toward the limit; rows older than a day are purged). `send_otp` returns the same response whether or not the account exists. A successful password reset also verifies the email and revokes all sessions.
- `auth/passwords.py` — bcrypt helpers and the `NewPassword` pydantic type (8 chars – 72 bytes; bcrypt 5.x raises on >72 bytes). `verify_password` runs a dummy check for missing users/OAuth-only accounts to avoid timing leaks.
- `auth/login.py` — the password is checked **before** revealing anything about account state (banned, unverified, OAuth-only) — preserve this order. Rate limited via `auth/rate_limit.py` (in-memory sliding window: 30 attempts/min per IP, 5 failures/15 min per email+IP → 429 with `Retry-After`). The limiter is per process — with multiple workers it needs a shared store.
- `auth/google.py` — verifies the Google ID token against `GOOGLE_CLIENT_IDS`. An existing *unverified* account with the same email is taken over (password cleared); a verified non-Google account gets 409.
- `auth/gorkaapi.py` — „Zaloguj przez GorkaAPI” (OIDC, wzorowane na `reference/python.py` ze skilla https://gorkaapi.pl/brand/gorkaapi/SKILL.md) for the React Native app: the system browser opens `GET /api/auth/gorkaapi/login?app_redirect&code_challenge` (app's own PKCE S256), the server keeps `state` + its verifier in `oauth_login_requests`, `/callback` exchanges the code (Basic auth, secret only in `.env`), reads `/userinfo`, links the user by `sub` in `oauth_accounts` (provider `gorkaapi`, email linking like Google but a verified account is linked, not 409) and redirects to the deep link with a one-time 2-min code; the app trades it plus its verifier at `POST /api/auth/gorkaapi/token` for normal session tokens. `app_redirect` must exactly match `GORKA_APP_REDIRECTS`. GorkaAPI tokens are not stored. Verifying an existing account (`purpose='link'`): `POST /api/auth/gorkaapi/verify` (Bearer, any state) returns `{url}` to open in the browser; the callback only stores the GorkaAPI `sub`, and `POST /api/auth/gorkaapi/verify/complete` (Bearer + code + verifier, filtered by `user_id`) links it to the Bearer's account only — never by email; the GorkaAPI email may differ. `unverified` → `verified`; 409 `GORKAAPI_ALREADY_USED` (sub on another account) / `GORKAAPI_OTHER_LINKED`. Linking happens in `complete`, not in the callback, so a link sent to someone else cannot attach their school account to the sender.
- `message/email.py` — synchronous `smtplib` senders sharing one `_send`, run as background tasks. Mails are multipart (plain text + HTML with inline styles only — mail clients strip `<style>`); OTP mails share `_send_code_email`/`_render_code_html`, the app name is `APP_NAME`.
- `user/profile.py` — `GET /api/user/class` (id, name) and `POST /api/user/profile`; errors 409 `PROFILE_EXISTS`/`USERNAME_TAKEN`, 422 `CLASS_NOT_FOUND`. After creating the profile the account becomes `verified` right away if the email ends with `@EMAIL_WITH_AUTO_VERIFY` or a GorkaAPI account is already linked (`oauth_accounts`, provider from `OAUTH_PROVIDER`), otherwise `unverified`. These two variables are read via `os.environ` and are not in `config.py`/`.env.example` yet.
- `user/me.py` — `/api/user/me`, `/api/user/devices` (all sessions, with `is_this_device`; `is_logged_out` = revoked or expired) and `public_profile` for `/api/user/{user_id}` (only non-sensitive fields: no email).

## Database

`schema.sql` is the schema (auth tables `users`, `oauth_accounts`, `oauth_login_requests`, `otp_codes`, `sessions`; listing tables `classes`, `profiles` (PK = `users.id`, 1:1), `categories` (tree via `parent_id`), `listings`, `listing_images`, `filters` (`definition` JSON) and `listing_filters` (n:n, per-listing `value` JSON); `users.is_active` defaults to 0 and becomes 1 when the email is verified (OTP, password reset or Google); bans are `users.is_banned = 1` — never use `is_active` for bans; `users.state`: new accounts are `uncreated_account`, `POST /api/user/profile` (`user/profile.py`) creates the profile and sets `unverified` (identity awaiting confirmation) or directly `verified` (auto-verify, see `user/profile.py`); `POST /api/auth/gorkaapi/verify/complete` turns `unverified` into `verified`; `oauth_login_requests.purpose` is `login` or `link`; UUID `CHAR(36)` ids; `DATETIME(3)` in UTC — use `UTC_TIMESTAMP(3)` in SQL or naive UTC datetimes in Python). It is auto-imported only when the `mysql_data` Docker volume is first created; schema changes require recreating the volume or migrating manually.
