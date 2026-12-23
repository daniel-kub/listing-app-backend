# Zmiany na przyszłość

Pomysły i znane braki po pierwszej becie, stan na 23 grudnia 2026. Nic z tej listy nie jest zrobione.

## Przed publikacją w sklepach

- [ ] **Strona WWW do usuwania konta.** Google Play wymaga linku, przez który można poprosić o usunięcie konta bez aplikacji. Samo usuwanie w API już jest (`/api/auth/delete-account`), ale wymaga zalogowania.
- [ ] **Polityka prywatności i regulamin**, w tym informacja, że treść i zdjęcia ogłoszeń ocenia Claude API (Anthropic), a wśród użytkowników są niepełnoletni. `verification/terms.md` to instrukcja dla modelu, nie regulamin.
- [ ] **Publiczny kontakt** do administracji; App Store wymaga go przy treściach użytkowników.
- [ ] **Włączenie weryfikacji AI na produkcji** (`.railway/railway.ts` ma `AI_VERIFICATION_MODE: "false"`).

## Znane błędy

Mają testy oznaczone `xfail` z powodem zaczynającym się od `BŁĄD`.

- [ ] `device_name` powyżej 100 znaków albo User-Agent powyżej 512 daje przy logowaniu 500. Wystarczy przycinać. Web trafi na to najłatwiej.
- [ ] `NaN` w JSON-ie przy edycji ogłoszenia daje 500 zamiast 422.

## iOS

- [ ] **Push.** `getDevicePushTokenAsync` z Expo daje na iOS token APNs, a backend wysyła przez FCM. Aplikacja musi pobierać token FCM (np. `@react-native-firebase/messaging`), klucz APNs trzeba wgrać do Firebase, a w `push/fcm.py` dodać sekcję `apns` (dźwięk, `thread-id`, licznik na ikonie).
- [ ] **Sign in with Apple.** Przy logowaniu Google Apple wymaga równoważnej opcji pozwalającej ukryć e-mail. Najprostsza alternatywa to ukryć Google na iOS. Przy wdrożeniu: tabela `oauth_accounts` wystarczy, ale trzeba obsłużyć adresy Hide My Email i unieważniać token Apple przy usuwaniu konta.
- [ ] **HEIC.** Backend przyjmuje JPEG, PNG i WebP. Sprawdzić na iPhonie, co wysyła aplikacja; w razie potrzeby konwertować w niej albo dodać `pillow-heif`.
- [ ] Dopisać client ID iOS do `GOOGLE_CLIENT_IDS`.

## Web

- [ ] **Jedna domena albo CORS.** Prościej reverse proxy dla strony i API. Inaczej `CORSMiddleware` z nagłówkami `authorization`, `refresh-token`, `session-id` i odsłoniętym `Retry-After`.
- [ ] **Refresh token w ciasteczku `HttpOnly`** z ochroną przed CSRF. Teraz wraca w JSON-ie, więc w `localStorage` mógłby go wykraść XSS.
- [ ] **Kilka kart.** Użycie starego refresh tokenu po 30 s unieważnia sesję, więc karty muszą dzielić token i odświeżać go pojedynczo (np. Web Locks).
- [ ] **Zdjęcia z czatu** wymagają nagłówka `Authorization`: pobierać przez `fetch` i pokazywać jako blob.
- [ ] Dodać adres strony do `GORKA_APP_REDIRECTS`.
- [ ] Web push: service worker, a na iPhonie także strona dodana do ekranu głównego.

## Sesje i limity

- [ ] **Zgubiona odpowiedź przy odświeżaniu tokenu** (uśpiona aplikacja, słaby zasięg) wylogowuje, gdy ponowienie nastąpi po ponad 30 s. Rozważyć dłuższe okno albo potwierdzanie nowego tokenu.
- [ ] **30 logowań na minutę z jednego IP** może nie wystarczyć szkole za jednym adresem.

## Weryfikacja ogłoszeń

- [ ] Zestaw przykładowych ogłoszeń z oczekiwaną decyzją, żeby mierzyć skutki zmian w `terms.md`.
- [ ] Pokazywanie autorowi powodu odrzucenia. Obecna notatka jest pisana dla administratora, więc potrzebny byłby osobny tekst.
- [ ] Powiadomienie autora o decyzji i administratora o ogłoszeniach, których model nie rozstrzygnął.
- [ ] Moderacja awatarów, nicków i zdjęć w czacie. Teraz działają tam tylko zgłoszenia.

## Usuwanie konta

- [ ] Znikają też zgłoszenia na usuniętą osobę, a na ten sam adres można założyć nowe konto. Jeśli będzie to nadużywane, zachowywać zanonimizowane zgłoszenia.
- [ ] Zdarzenie WebSocket dla rozmówcy. Teraz rozmowa znika dopiero po odświeżeniu listy.

## Skalowanie

- [ ] Kilka instancji wymaga Redisa (limity i zdarzenia czatu) oraz wspólnego magazynu na zdjęcia zamiast wolumenu.
- [ ] Automatyczne migracje bazy (np. Alembic) zamiast ręcznych skryptów.
- [ ] Kopie zapasowe bazy i zdjęć.
- [ ] Edycja zdjęć w istniejącym ogłoszeniu.
