-- Zdjęcia w czacie i powiadomienia push. Dla baz założonych przed 2026-12-23 (nowe mają te tabele ze schema.sql).
-- Tylko dodaje tabele, nie zmienia istniejących danych; można uruchomić ponownie.
SET NAMES utf8mb4;

-- Zdjęcie w wiadomości (najwyżej jedno); plik w UPLOAD_DIR/chat, wydawany tylko uczestnikom rozmowy.
CREATE TABLE IF NOT EXISTS message_images (
    message_id  BIGINT UNSIGNED   NOT NULL,
    file_name   VARCHAR(64)       NOT NULL,
    width       SMALLINT UNSIGNED NOT NULL,        -- wymiary, żeby aplikacja znała proporcje przed pobraniem
    height      SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (message_id),
    CONSTRAINT fk_message_images_message FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Token FCM telefonu do powiadomień push (push/tokens.py): jeden na sesję, a telefon należy do jednej sesji.
CREATE TABLE IF NOT EXISTS push_tokens (
    session_id  CHAR(36)      NOT NULL,
    token       VARCHAR(512)  CHARACTER SET ascii COLLATE ascii_bin NOT NULL,  -- wielkość liter ma znaczenie
    updated_at  DATETIME(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (session_id),
    UNIQUE KEY uq_push_tokens_token (token),
    CONSTRAINT fk_push_tokens_session FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
