
CREATE TABLE users (
    id                 CHAR(36)     NOT NULL DEFAULT (UUID()),
    email              VARCHAR(255) NOT NULL,       -- kolacja *_ci = bez rozróżniania wielkości liter
    password_hash      VARCHAR(255) NULL,           -- NULL = konto tylko przez OAuth
    email_verified_at  DATETIME(3)  NULL,           -- NULL = niezweryfikowany
    is_active          TINYINT(1)   NOT NULL DEFAULT 0, -- 0 = niezweryfikowany email, 1 = aktywny
    is_banned          TINYINT(1)   NOT NULL DEFAULT 0, -- 1 = konto zbanowane
    -- stan konta: uncreated_account = rejestracja rozpoczęta, unverified = niepotwierdzona tozszamość,
    -- verified = zwykły zweryfikowany użytkownik, admin = administrator
    state              ENUM('uncreated_account', 'unverified', 'verified', 'admin')
                                    NOT NULL DEFAULT 'uncreated_account',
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
-- Logowanie przez OAuth z aplikacji mobilnej (auth/gorkaapi.py): `state` i weryfikator PKCE
-- dla providera, a po callbacku jednorazowy kod, który aplikacja wymienia na sesję.
CREATE TABLE oauth_login_requests (
    id                  CHAR(36)     NOT NULL DEFAULT (UUID()),
    provider            VARCHAR(50)  NOT NULL,        -- 'gorkaapi'
    purpose             ENUM('login', 'link') NOT NULL DEFAULT 'login', -- link = weryfikacja zalogowanego konta
    state_hash          CHAR(64)     NOT NULL,        -- SHA-256 (hex) parametru state
    code_verifier       VARCHAR(128) NOT NULL,        -- PKCE wobec providera, tylko na serwerze
    app_redirect        VARCHAR(255) NOT NULL,        -- deep link aplikacji
    app_code_challenge  CHAR(43)     NOT NULL,        -- PKCE S256 aplikacji wobec nas
    login_code_hash     CHAR(64)     NULL,            -- SHA-256 jednorazowego kodu dla aplikacji
    user_id             CHAR(36)     NULL,            -- login: po callbacku; link: konto z Bearera
    provider_user_id    VARCHAR(255) NULL,            -- link: `sub` z GorkaAPI, przypinany w /verify/complete
    provider_email      VARCHAR(255) NULL,
    created_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    expires_at          DATETIME(3)  NOT NULL,
    callback_at         DATETIME(3)  NULL,            -- state zużyty
    used_at             DATETIME(3)  NULL,            -- kod logowania zużyty
    PRIMARY KEY (id),
    UNIQUE KEY uq_oauth_login_state (state_hash),
    UNIQUE KEY uq_oauth_login_code (login_code_hash),
    KEY idx_oauth_login_cleanup (created_at),
    CONSTRAINT fk_oauth_login_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE otp_codes (
    id          CHAR(36)     NOT NULL DEFAULT (UUID()),
    user_id     CHAR(36)     NOT NULL,
    purpose     VARCHAR(30)  NOT NULL,              -- 'register', 'reset_password'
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

-- ---------------------------------------------------------------------------
-- Profil i klasy
-- ---------------------------------------------------------------------------
CREATE TABLE classes (
    id    SMALLINT UNSIGNED NOT NULL AUTO_INCREMENT,
    name  VARCHAR(100)      NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_classes_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE profiles (
    id          CHAR(36)          NOT NULL,         -- = users.id (relacja 1:1)
    username    VARCHAR(50)       NOT NULL,         -- publiczna nazwa użytkownika
    first_name  VARCHAR(100)      NOT NULL,         -- prawdziwe imię
    last_name   VARCHAR(100)      NOT NULL,         -- prawdziwe nazwisko
    class_id    SMALLINT UNSIGNED NULL,
    -- TODO: zdjęcie profilowe (opcjonalne) — zapomniałem o nim wspomnieć przy
    -- projektowaniu bazy, np. avatar_file_name VARCHAR(255) NULL.
    created_at  DATETIME(3)       NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at  DATETIME(3)       NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_profiles_username (username),
    KEY idx_profiles_class (class_id),
    CONSTRAINT fk_profiles_user  FOREIGN KEY (id)       REFERENCES users(id)   ON DELETE CASCADE,
    CONSTRAINT fk_profiles_class FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Kategorie (drzewo przez parent_id)
-- ---------------------------------------------------------------------------
CREATE TABLE categories (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name       VARCHAR(100) NOT NULL,
    parent_id  INT UNSIGNED NULL,                   -- NULL = kategoria główna
    PRIMARY KEY (id),
    UNIQUE KEY uq_categories_parent_name (parent_id, name),
    CONSTRAINT fk_categories_parent FOREIGN KEY (parent_id) REFERENCES categories(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Ogłoszenia i zdjęcia
-- ---------------------------------------------------------------------------
CREATE TABLE listings (
    id           CHAR(36)      NOT NULL DEFAULT (UUID()),
    user_id      CHAR(36)      NOT NULL,            -- autor ogłoszenia
    name         VARCHAR(200)  NOT NULL,
    price        DECIMAL(12,2) NOT NULL,            -- DECIMAL, nie FLOAT (brak błędów zaokrągleń)
    category_id  INT UNSIGNED  NOT NULL,
    description  TEXT          NULL,
    created_at   DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at   DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_listings_user (user_id),
    KEY idx_listings_category (category_id),
    CONSTRAINT chk_listings_price CHECK (price >= 0),
    CONSTRAINT fk_listings_user     FOREIGN KEY (user_id)     REFERENCES users(id)      ON DELETE CASCADE,
    CONSTRAINT fk_listings_category FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE listing_images (
    id          CHAR(36)          NOT NULL DEFAULT (UUID()),
    listing_id  CHAR(36)          NOT NULL,
    file_name   VARCHAR(255)      NOT NULL,         -- nazwa pliku w storage, nie cały plik
    position    SMALLINT UNSIGNED NOT NULL DEFAULT 0, -- kolejność wyświetlania (0 = główne)
    created_at  DATETIME(3)       NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_listing_images_file (file_name),
    KEY idx_listing_images_listing (listing_id, position),
    CONSTRAINT fk_listing_images_listing FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Filtry (n:n z ogłoszeniami)
-- filters.definition opisuje filtr, np. {"type": "select", "options": ["nowy", "używany"]}
--                                     albo {"type": "range", "unit": "km", "min": 0}
-- listing_filters.value to wartość filtra dla danego ogłoszenia, np. "nowy" albo 125000
-- ---------------------------------------------------------------------------
CREATE TABLE filters (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name        VARCHAR(100) NOT NULL,
    definition  JSON         NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_filters_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE listing_filters (
    listing_id  CHAR(36)     NOT NULL,
    filter_id   INT UNSIGNED NOT NULL,
    value       JSON         NOT NULL,
    PRIMARY KEY (listing_id, filter_id),
    KEY idx_listing_filters_filter (filter_id),
    CONSTRAINT fk_listing_filters_listing FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE,
    CONSTRAINT fk_listing_filters_filter  FOREIGN KEY (filter_id)  REFERENCES filters(id)  ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Dane startowe: klasy 1–4 (A, B, C, T) oraz 5T.
INSERT INTO classes (name) VALUES
    ('1A'), ('1B'), ('1C'), ('1T'),
    ('2A'), ('2B'), ('2C'), ('2T'),
    ('3A'), ('3B'), ('3C'), ('3T'),
    ('4A'), ('4B'), ('4C'), ('4T'),
    ('5T');
