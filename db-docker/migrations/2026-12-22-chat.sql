-- Czat. Dla baz założonych przed 2026-12-22 (nowe mają te tabele ze schema.sql).
-- Tylko dodaje tabele, nie zmienia istniejących danych; można uruchomić ponownie.
SET NAMES utf8mb4;

-- Rozmowa kupującego z autorem ogłoszenia: jedna na parę (ogłoszenie, kupujący).
CREATE TABLE IF NOT EXISTS conversations (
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

CREATE TABLE IF NOT EXISTS messages (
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
