-- Blokowanie i zgłoszenia. Uruchom po 2026-12-22-chat.sql.
-- Tylko dodaje tabele, nie zmienia istniejących danych; można uruchomić ponownie.
SET NAMES utf8mb4;

-- Kto kogo zablokował (user/blocks.py). Blokada działa w obie strony: żadna z osób nie napisze do drugiej.
CREATE TABLE IF NOT EXISTS user_blocks (
    blocker_id  CHAR(36)     NOT NULL,
    blocked_id  CHAR(36)     NOT NULL,
    created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (blocker_id, blocked_id),
    KEY idx_user_blocks_blocked (blocked_id),
    CONSTRAINT fk_user_blocks_blocker FOREIGN KEY (blocker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_user_blocks_blocked FOREIGN KEY (blocked_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Zgłoszenia do administracji (report/, admin/reports.py).
CREATE TABLE IF NOT EXISTS reports (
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
