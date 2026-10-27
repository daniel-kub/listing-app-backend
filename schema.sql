
CREATE TABLE users (
    id                 CHAR(36)     NOT NULL DEFAULT (UUID()),
    email              VARCHAR(255) NOT NULL,       -- kolacja *_ci = bez rozróżniania wielkości liter
    password_hash      VARCHAR(255) NULL,           -- NULL = konto tylko przez OAuth
    email_verified_at  DATETIME(3)  NULL,           -- NULL = niezweryfikowany
    is_active          TINYINT(1)   NOT NULL DEFAULT 1,
    created_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE oauth_accounts (
    id                CHAR(36)     NOT NULL DEFAULT (UUID()),
    user_id           CHAR(36)     NOT NULL,
    provider          VARCHAR(50)  NOT NULL,        -- 'google', 'github', ...
    provider_user_id  VARCHAR(255) NOT NULL,        -- ID użytkownika u providera
    provider_email    VARCHAR(255) NULL,
    created_at        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_oauth_provider_user (provider, provider_user_id),
    KEY idx_oauth_user (user_id),
    CONSTRAINT fk_oauth_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE otp_codes (
    id          CHAR(36)     NOT NULL DEFAULT (UUID()),
    user_id     CHAR(36)     NOT NULL,
    purpose     VARCHAR(30)  NOT NULL,              -- 'password_reset', 'email_verify'
    code_hash   CHAR(64)     NOT NULL,              -- HMAC-SHA256 (hex) kodu, z sekretem serwera; NIE sam kod
    attempts    TINYINT UNSIGNED NOT NULL DEFAULT 0,-- licznik błędnych prób (limit np. 5)
    expires_at  DATETIME(3)  NOT NULL,              -- np. teraz + 10 minut
    used_at     DATETIME(3)  NULL,                  -- NULL = jeszcze nieużyty
    created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_otp_user_purpose (user_id, purpose),
    CONSTRAINT fk_otp_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE sessions (
    id               CHAR(36)     NOT NULL DEFAULT (UUID()),   -- to jest "sid" w JWT
    user_id          CHAR(36)     NOT NULL,
    token_hash       CHAR(64)     NOT NULL,         -- SHA-256 (hex) aktualnego refresh tokenu
    prev_token_hash  CHAR(64)     NULL,             -- poprzedni hash (wykrywanie kradzieży)
    rotated_at       DATETIME(3)  NULL,             -- ostatnia rotacja (okno tolerancji 30-60 s)
    -- opis urządzenia (device_* od klienta = tylko etykieta, nie do logiki bezpieczeństwa)
    device_type      VARCHAR(30)  NULL,             -- 'android', 'ios', 'mac', 'windows' (do grupowania)
    device_name      VARCHAR(100) NULL,             -- 'Galaxy S22', 'Chrome na macOS'
    user_agent       VARCHAR(512) NULL,
    ip_address       VARCHAR(45)  NULL,             -- IPv4/IPv6 jako tekst, z requestu po stronie serwera
    country          VARCHAR(2)   NULL,             -- kod kraju z GeoIP
    city             VARCHAR(100) NULL,
    created_at       DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    last_used_at     DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    expires_at       DATETIME(3)  NOT NULL,         -- np. teraz + 30 dni (przesuwane przy odświeżeniu)
    revoked_at       DATETIME(3)  NULL,             -- NULL = sesja aktywna
    PRIMARY KEY (id),
    UNIQUE KEY uq_sessions_token (token_hash),
    UNIQUE KEY uq_sessions_prev_token (prev_token_hash),  -- wiele NULL jest dozwolonych
    KEY idx_sessions_user_active (user_id, revoked_at),   -- MySQL nie ma indeksów częściowych
    KEY idx_sessions_cleanup (expires_at),
    CONSTRAINT fk_sessions_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;