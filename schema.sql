-- Dane startowe mają polskie znaki: klient mysql nie może zgadywać kodowania.
SET NAMES utf8mb4;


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

-- Token FCM telefonu do powiadomień push (push/tokens.py): jeden na sesję, a telefon należy do jednej sesji.
CREATE TABLE push_tokens (
    session_id  CHAR(36)      NOT NULL,
    token       VARCHAR(512)  CHARACTER SET ascii COLLATE ascii_bin NOT NULL,  -- wielkość liter ma znaczenie
    updated_at  DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (session_id),
    UNIQUE KEY uq_push_tokens_token (token),
    CONSTRAINT fk_push_tokens_session FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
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
    avatar_file_name VARCHAR(255) NULL,             -- plik w UPLOAD_DIR/avatars; NULL = brak zdjęcia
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
    -- Weryfikacja przez AI (JEV), gdy AI_VERIFICATION_MODE=true: nowe ogłoszenie ma `pending`,
    -- verification/cron.py przestawia na `processing`, a JEV na `accepted` albo `rejected`.
    -- Przy AI_VERIFICATION_MODE=false ogłoszenie od razu dostaje `accepted`.
    -- Publicznie pokazujemy tylko `accepted`.
    verification_status       ENUM('pending', 'processing', 'accepted', 'rejected')
                                            NOT NULL DEFAULT 'pending',
    verification_note         VARCHAR(500)  NULL,  -- uzasadnienie od JEV (np. powód odrzucenia)
    verification_attempts     TINYINT UNSIGNED NOT NULL DEFAULT 0, -- ile razy cron próbował
    verification_started_at   DATETIME(3)   NULL,  -- kiedy cron wziął ogłoszenie
    verification_finished_at  DATETIME(3)   NULL,  -- kiedy JEV wydał decyzję
    created_at   DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at   DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_listings_user (user_id),
    KEY idx_listings_category (category_id),
    KEY idx_listings_verification (verification_status, created_at),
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

-- Polubione ogłoszenia (n:n użytkownik–ogłoszenie).
CREATE TABLE listing_favorites (
    user_id     CHAR(36)     NOT NULL,
    listing_id  CHAR(36)     NOT NULL,
    created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id, listing_id),
    KEY idx_listing_favorites_listing (listing_id),
    CONSTRAINT fk_listing_favorites_user    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
    CONSTRAINT fk_listing_favorites_listing FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Czat (chat/)
-- ---------------------------------------------------------------------------
-- Rozmowa kupującego z autorem ogłoszenia: jedna na parę (ogłoszenie, kupujący).
CREATE TABLE conversations (
    id                    CHAR(36)        NOT NULL DEFAULT (UUID()),
    listing_id            CHAR(36)        NULL,            -- NULL = ogłoszenie usunięto, rozmowa zostaje
    listing_name          VARCHAR(200)    NOT NULL,        -- nazwa z chwili rozpoczęcia rozmowy
    buyer_id              CHAR(36)        NOT NULL,        -- kto zaczął rozmowę
    seller_id             CHAR(36)        NOT NULL,        -- autor ogłoszenia
    last_message_id       BIGINT UNSIGNED NULL,            -- NULL = jeszcze bez wiadomości (ukryta na liście)
    buyer_last_read_id    BIGINT UNSIGNED NOT NULL DEFAULT 0,
    seller_last_read_id   BIGINT UNSIGNED NOT NULL DEFAULT 0,
    created_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_conversations_listing_buyer (listing_id, buyer_id),
    KEY idx_conversations_buyer (buyer_id, last_message_id),
    KEY idx_conversations_seller (seller_id, last_message_id),
    CONSTRAINT fk_conversations_listing FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE SET NULL,
    CONSTRAINT fk_conversations_buyer   FOREIGN KEY (buyer_id)   REFERENCES users(id)    ON DELETE CASCADE,
    CONSTRAINT fk_conversations_seller  FOREIGN KEY (seller_id)  REFERENCES users(id)    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE messages (
    id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, -- rosnące: kolejność i stronicowanie
    conversation_id  CHAR(36)        NOT NULL,
    sender_id        CHAR(36)        NOT NULL,
    client_id        CHAR(36)        NULL,            -- UUID z aplikacji: ponowienie nie tworzy duplikatu
    body             VARCHAR(2000)   NOT NULL,
    created_at       DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_messages_conversation (conversation_id, id),
    UNIQUE KEY uq_messages_client (conversation_id, sender_id, client_id),
    CONSTRAINT fk_messages_conversation FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE,
    CONSTRAINT fk_messages_sender       FOREIGN KEY (sender_id)       REFERENCES users(id)         ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Zdjęcie w wiadomości (najwyżej jedno); plik w UPLOAD_DIR/chat, wydawany tylko uczestnikom rozmowy.
CREATE TABLE message_images (
    message_id  BIGINT UNSIGNED   NOT NULL,
    file_name   VARCHAR(64)       NOT NULL,
    width       SMALLINT UNSIGNED NOT NULL,        -- wymiary, żeby aplikacja znała proporcje przed pobraniem
    height      SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (message_id),
    CONSTRAINT fk_message_images_message FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Blokowanie i zgłoszenia
-- ---------------------------------------------------------------------------
-- Kto kogo zablokował (user/blocks.py). Blokada działa w obie strony: żadna z osób nie napisze do drugiej.
CREATE TABLE user_blocks (
    blocker_id  CHAR(36)     NOT NULL,
    blocked_id  CHAR(36)     NOT NULL,
    created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (blocker_id, blocked_id),
    KEY idx_user_blocks_blocked (blocked_id),
    CONSTRAINT fk_user_blocks_blocker FOREIGN KEY (blocker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_user_blocks_blocked FOREIGN KEY (blocked_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Zgłoszenia do administracji (report/, admin/reports.py).
CREATE TABLE reports (
    id                CHAR(36)        NOT NULL DEFAULT (UUID()),
    reporter_id       CHAR(36)        NOT NULL,
    reported_user_id  CHAR(36)        NOT NULL,        -- osoba, autor ogłoszenia albo rozmówca
    target_type       ENUM('user', 'listing', 'conversation') NOT NULL,
    listing_id        CHAR(36)        NULL,            -- NULL także po usunięciu ogłoszenia
    listing_name      VARCHAR(200)    NULL,            -- nazwa z chwili zgłoszenia
    conversation_id   CHAR(36)        NULL,
    last_message_id   BIGINT UNSIGNED NULL,            -- admin widzi rozmowę tylko do tej wiadomości
    reason            ENUM('spam', 'scam', 'harassment', 'inappropriate', 'other') NOT NULL,
    description       VARCHAR(1000)   NULL,
    status            ENUM('open', 'resolved', 'dismissed') NOT NULL DEFAULT 'open',
    admin_note        VARCHAR(1000)   NULL,            -- tylko dla administracji
    handled_by        CHAR(36)        NULL,
    handled_at        DATETIME(3)     NULL,
    created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_reports_status (status, created_at),
    KEY idx_reports_reporter (reporter_id, status),
    KEY idx_reports_reported (reported_user_id),
    CONSTRAINT fk_reports_reporter     FOREIGN KEY (reporter_id)      REFERENCES users(id)         ON DELETE CASCADE,
    CONSTRAINT fk_reports_reported     FOREIGN KEY (reported_user_id) REFERENCES users(id)         ON DELETE CASCADE,
    CONSTRAINT fk_reports_listing      FOREIGN KEY (listing_id)       REFERENCES listings(id)      ON DELETE SET NULL,
    CONSTRAINT fk_reports_conversation FOREIGN KEY (conversation_id)  REFERENCES conversations(id) ON DELETE SET NULL,
    CONSTRAINT fk_reports_handled_by   FOREIGN KEY (handled_by)       REFERENCES users(id)         ON DELETE SET NULL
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

-- Które filtry są dostępne w danej kategorii. Podkategorie dziedziczą filtry przodków,
-- więc wystarczy przypiąć filtr do najwyższej kategorii, której dotyczy.
-- Filtry ogłoszenia są opcjonalne: listing_filters może nie mieć żadnego wiersza.
CREATE TABLE category_filters (
    category_id  INT UNSIGNED NOT NULL,
    filter_id    INT UNSIGNED NOT NULL,
    PRIMARY KEY (category_id, filter_id),
    KEY idx_category_filters_filter (filter_id),
    CONSTRAINT fk_category_filters_category FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE,
    CONSTRAINT fk_category_filters_filter   FOREIGN KEY (filter_id)   REFERENCES filters(id)    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Dane startowe: klasy 1–4 (A, B, C, T) oraz 5T.
INSERT INTO classes (name) VALUES
    ('1A'), ('1B'), ('1C'), ('1T'),
    ('2A'), ('2B'), ('2C'), ('2T'),
    ('3A'), ('3B'), ('3C'), ('3T'),
    ('4A'), ('4B'), ('4C'), ('4T'),
    ('5T');

-- Dane startowe: kategorie. Ogłoszenie można dodać tylko w kategorii bez podkategorii (liściu).
INSERT INTO categories (id, name, parent_id) VALUES
    (1,  'Książki i podręczniki', NULL),
    (2,  'Elektronika', NULL),
    (3,  'Przybory szkolne', NULL),
    (4,  'Ubrania', NULL),
    (5,  'Sport i rekreacja', NULL),
    (6,  'Korepetycje i usługi', NULL),
    (7,  'Inne', NULL),
    (8,  'Podręczniki', 1),
    (9,  'Lektury', 1),
    (10, 'Zbiory zadań i repetytoria', 1),
    (11, 'Telefony', 2),
    (12, 'Komputery i laptopy', 2),
    (13, 'Kalkulatory', 2),
    (14, 'Akcesoria elektroniczne', 2),
    (15, 'Zeszyty i papier', 3),
    (16, 'Przybory do pisania i rysowania', 3),
    (17, 'Plecaki i piórniki', 3),
    (18, 'Odzież', 4),
    (19, 'Obuwie', 4),
    (20, 'Odzież sportowa', 4);

-- Dane startowe: filtry. Typy w definition: select (wartość z options), range (liczba
-- w granicach min/max), boolean (true/false) — sprawdza je listing/create.py.
INSERT INTO filters (id, name, definition) VALUES
    (1, 'Stan',      '{"type": "select", "options": ["nowy", "jak nowy", "używany", "uszkodzony"]}'),
    (2, 'Klasa',     '{"type": "select", "options": ["1", "2", "3", "4", "5"]}'),
    (3, 'Przedmiot', '{"type": "select", "options": ["polski", "matematyka", "angielski", "niemiecki", "historia", "WOS", "biologia", "chemia", "fizyka", "geografia", "informatyka", "przedmioty zawodowe", "inny"]}'),
    (4, 'Poziom',    '{"type": "select", "options": ["podstawowy", "rozszerzony"]}'),
    (5, 'Rozmiar',   '{"type": "select", "options": ["XS", "S", "M", "L", "XL", "XXL"]}'),
    (6, 'Rozmiar buta', '{"type": "range", "unit": "EU", "min": 20, "max": 50}'),
    (7, 'Z notatkami', '{"type": "boolean"}');

INSERT INTO category_filters (category_id, filter_id) VALUES
    -- Stan: wszystko poza usługami (dziedziczone przez podkategorie)
    (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (7, 1),
    -- Podręczniki i zbiory zadań
    (8, 2), (8, 3), (8, 4), (8, 7),
    (10, 2), (10, 3), (10, 4), (10, 7),
    -- Korepetycje
    (6, 3), (6, 4),
    -- Ubrania
    (18, 5), (20, 5),
    (19, 6);
