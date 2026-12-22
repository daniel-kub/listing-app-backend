# Listing App — backend

Backend aplikacji z ogłoszeniami (marketplace), napisany w **FastAPI** z bazą **MySQL**.

Obecnie gotowy jest moduł kont użytkowników: rejestracja z weryfikacją e-mail, logowanie hasłem, przez Google i przez GorkaAPI (konto szkolne), zakładanie profilu i weryfikacja tożsamości, reset hasła, sesje na wielu urządzeniach oraz zarządzanie urządzeniami. Moduł ogłoszeń jest w przygotowaniu.

## Spis treści

- [Stack](#stack)
- [Najważniejsze rozwiązania](#najważniejsze-rozwiązania)
- [Uruchomienie](#uruchomienie)
- [Wdrożenie na Railway](#wdrożenie-na-railway)
- [Struktura projektu](#struktura-projektu)
- [API](#api)
  - [Konwencje](#konwencje)
  - [Przepływ tokenów](#przepływ-tokenów)
  - [Rejestracja i weryfikacja e-mail](#rejestracja-i-weryfikacja-e-mail)
  - [Logowanie](#logowanie)
  - [GorkaAPI](#gorkaapi)
  - [Sesja i wylogowanie](#sesja-i-wylogowanie)
  - [Reset hasła](#reset-hasła)
  - [Stan konta](#stan-konta)
  - [Użytkownik](#użytkownik)
  - [Czat](#czat)
  - [Blokowanie i zgłaszanie](#blokowanie-i-zgłaszanie)
  - [Panel administracyjny](#panel-administracyjny)
  - [Limity](#limity)
- [Baza danych](#baza-danych)

## Stack

| Warstwa | Technologia |
|---|---|
| Framework | FastAPI, Uvicorn |
| Baza danych | MySQL 8 (`mysql-connector-python`, pula połączeń) |
| Hasła | bcrypt |
| Tokeny | JWT HS256 (PyJWT) + nieprzezroczyste refresh tokeny |
| Logowanie Google | `google-auth` (weryfikacja ID tokenu) |
| Logowanie GorkaAPI | OIDC z PKCE S256 (`requests`) |
| E-mail | SMTP (`smtplib`), wysyłka w tle przez `BackgroundTasks` |

## Najważniejsze rozwiązania

- **Krótki access token, rotowany refresh token.** Access token (JWT) żyje 15 minut. Refresh token (30 dni) jest przy każdym odświeżeniu wymieniany na nowy, a w bazie trzymany jest tylko jego hash SHA-256.
- **Wykrywanie kradzieży tokenu.** Użycie już wymienionego refresh tokenu, po krótkim oknie tolerancji, unieważnia całą sesję. Wylogowuje to zarówno właściciela, jak i złodzieja.
- **Natychmiastowe wylogowanie i ban.** Każde żądanie sprawdza w bazie, czy sesja jest aktywna, a konto nie jest zbanowane. Nie trzeba czekać, aż access token wygaśnie.
- **Kody OTP bez przechowywania kodu.** W bazie jest tylko HMAC-SHA256 z sekretem serwera. Kod ważny jest 10 minut i ma limit 5 prób. Weryfikacja działa w transakcji z blokadą wierszy (`SELECT … FOR UPDATE`).
- **Brak wycieku informacji o kontach.** Logowanie najpierw sprawdza hasło, a dopiero potem zdradza stan konta (niezweryfikowane, zbanowane). Wysyłka kodów zwraca tę samą odpowiedź niezależnie od tego, czy konto istnieje. Dla nieistniejących kont wykonywane jest sztuczne porównanie bcrypt, żeby czas odpowiedzi był taki sam.
- **Limity.** Liczba prób logowania i wysyłek kodów jest ograniczona (szczegóły w sekcji [Limity](#limity)).
- **Reset hasła wylogowuje wszystkie urządzenia.**
- **Ochrona przed zajęciem adresu e-mail.** Niezweryfikowane konto założone na cudzy adres zostaje przejęte przez właściciela, gdy zaloguje się przez Google. Hasło ustawione przez nieznaną osobę jest wtedy kasowane.
- **Bezpieczne przypinanie konta szkolnego.** Weryfikacja przez GorkaAPI przypina konto szkolne tylko do konta z nagłówka `Authorization`, i to dopiero w osobnym żądaniu aplikacji. Link wysłany komuś innemu nie przypnie jego konta szkolnego do nadawcy.
- **Sprzątanie bazy.** Zadanie w tle co godzinę usuwa stare sesje i kody OTP.

## Uruchomienie

### Wymagania

- Python 3.10+ (projekt rozwijany na 3.14)
- MySQL 8: lokalnie albo w Dockerze (gotowa konfiguracja w `db-docker/`)
- Konto SMTP do wysyłki maili (port 465 albo 587)
- Client ID z Google Cloud Console, jeśli ma działać logowanie przez Google
- Dane klienta OIDC w GorkaAPI (client id, secret, zarejestrowany adres callbacku)

### 1. Zależności

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. Baza danych

Najprościej w Dockerze:

```sh
docker compose -f db-docker/docker-compose.yml up -d --wait mysql
```

Baza `listing_app` będzie dostępna na `127.0.0.1:3306` (użytkownik `app`, hasło `password`). Schemat z `schema.sql` importuje się automatycznie przy pierwszym uruchomieniu. Więcej informacji jest w [`db-docker/README.md`](db-docker/README.md).

Przy własnym serwerze MySQL wystarczy utworzyć bazę i zaimportować schemat:

```sh
mysql -u <użytkownik> -p listing_app < schema.sql
```

### 3. Konfiguracja `.env`

Skopiuj `.env.example` do `.env` i uzupełnij wartości. Brak którejkolwiek zmiennej zatrzymuje start serwera z czytelnym komunikatem.

| Zmienna | Opis |
|---|---|
| `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_DB` | Połączenie z MySQL (dla Dockera: `127.0.0.1`, `app`, `password`, `listing_app`) |
| `EMAIL_SMTP` | Host SMTP, np. `smtp.gmail.com` |
| `EMAIL_NAME` | Login SMTP, używany też jako nadawca (`From`) |
| `EMAIL_PASSWORD` | Hasło SMTP (przy Gmailu: hasło aplikacji) |
| `EMAIL_PORT` | `465` (SSL) albo `587` (STARTTLS) |
| `JWT_SECRET` | Sekret do podpisywania access tokenów, min. 32 znaki |
| `OTP_SECRET` | Sekret do hashowania kodów OTP, min. 32 znaki |
| `GOOGLE_CLIENT_IDS` | Akceptowane Client ID Google, rozdzielone przecinkami (np. web, Android, iOS) |
| `GORKA_CLIENT_ID`, `GORKA_CLIENT_SECRET` | Dane klienta OIDC w GorkaAPI (sekret tylko w `.env`) |
| `GORKA_REDIRECT_URI` | Adres callbacku zarejestrowany w GorkaAPI, np. `http://localhost:8000/api/auth/gorkaapi/callback` |
| `GORKA_APP_REDIRECTS` | Dozwolone deep linki aplikacji, rozdzielone przecinkami, np. `listingapp://auth` |
| `EMAIL_WITH_AUTO_VERIFY` | Domena, np. szkolna: konta z mailem `@domena` są weryfikowane od razu po założeniu profilu |
| `OAUTH_PROVIDER` | Dostawca, którego przypięte konto daje automatyczną weryfikację po założeniu profilu (`gorkaapi`) |

Sekrety można wygenerować poleceniem:

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

> Zmiana `JWT_SECRET` unieważnia wszystkie access tokeny, a zmiana `OTP_SECRET` wszystkie wysłane, jeszcze niewykorzystane kody.

### 4. Start serwera

```sh
.venv/bin/fastapi dev main.py     # tryb deweloperski z przeładowaniem
.venv/bin/fastapi run main.py     # tryb produkcyjny
```

API działa pod `http://localhost:8000`, a interaktywna dokumentacja (Swagger) pod `http://localhost:8000/docs`.

> Za reverse proxy (nginx, Cloudflare) uruchamiaj serwer z `--proxy-headers`. Bez tego limity i lista urządzeń będą widzieć IP proxy zamiast IP użytkownika.

## Wdrożenie na Railway

Całe środowisko (API, MySQL, wolumen na zdjęcia) opisuje [`.railway/railway.ts`](.railway/railway.ts). To następca `railway.json`/`railway.toml`, których Railway przestaje czytać 1 stycznia 2027.

> **E-maile wymagają planu Pro.** Na planach Free, Trial i Hobby Railway blokuje SMTP, więc kody OTP nie dojdą.

Pierwsze wdrożenie (kod musi być już na `main` w GitHubie, a Railway mieć dostęp do repozytorium):

```sh
npm i -g @railway/cli
npm install --prefix .railway
railway login
railway init                 # nowy, pusty projekt
railway config plan          # podgląd zmian
railway config apply         # tworzy usługi
railway domain --service api # publiczny adres
```

Pierwszy start API nie powiedzie się, dopóki w panelu Railway (usługa `api` → Variables) nie ma zmiennych: `EMAIL_SMTP`, `EMAIL_PORT`, `EMAIL_NAME`, `EMAIL_PASSWORD`, `EMAIL_WITH_AUTO_VERIFY`, `GOOGLE_CLIENT_IDS`, `GORKA_CLIENT_ID`, `GORKA_CLIENT_SECRET`. Po ich ustawieniu wdróż usługę ponownie. Resztę ustawia plik, a `JWT_SECRET` i `OTP_SECRET` losuje Railway. W panelu GorkaAPI dodaj callback `https://<domena>/api/auth/gorkaapi/callback`.

- Push na `main` wdraża kod. Zmiany w `railway.ts` wymagają `railway config apply`.
- Plik opisuje całe środowisko: zasób albo zmienna, której w nim nie ma, zostanie usunięta. Zawsze przejrzyj `railway config plan`.
- `init_db.py` przed każdym wdrożeniem ładuje `schema.sql` do pustej bazy, a gdy brakuje części tabel, zatrzymuje wdrożenie. Migracje uruchamia się ręcznie.
- Usługa musi mieć jedną instancję (limiter i czat są w pamięci procesu), a przez wolumen każde wdrożenie to krótka przerwa.

## Struktura projektu

```
main.py            # aplikacja, podpięcie routerów, zadanie sprzątające
config.py          # wczytanie i walidacja .env
db.py              # pula połączeń MySQL i db.cursor()
maintenance.py     # okresowe usuwanie starych sesji i kodów OTP
auth/
  router.py        # endpointy /api/auth/*
  login.py         # logowanie hasłem + limity prób
  google.py        # logowanie przez Google
  gorkaapi.py      # logowanie i weryfikacja konta przez GorkaAPI (OIDC)
  register.py      # rejestracja
  otp.py           # kody OTP: wysyłka, weryfikacja, reset hasła
  session.py       # tokeny, odświeżanie, unieważnianie sesji
  passwords.py     # bcrypt i walidacja haseł
  rate_limit.py    # limiter w pamięci
user/
  router.py        # endpointy /api/user/*
  me.py            # dane użytkownika i lista urządzeń
  profile.py       # lista klas i zakładanie profilu
chat/
  router.py        # endpointy /api/chat/* i WebSocket
  conversations.py # rozmowy i wiadomości
  hub.py           # połączenia WebSocket
admin/
  router.py        # endpointy /api/admin/*
  users.py         # tworzenie, weryfikacja, bany
  listings.py      # moderacja ogłoszeń
  reports.py       # zgłoszenia
  catalog.py       # kategorie i filtry
  stats.py         # liczniki
report/            # POST /api/report
message/email.py   # wysyłka maili
schema.sql         # schemat bazy
```

## API

### Konwencje

- Wszystkie żądania i odpowiedzi są w formacie JSON.
- Komunikaty błędów są po polsku i mają postać `{"detail": "…"}`.
- Błędy walidacji danych zwracają **422** z listą błędów w `detail` (standard FastAPI).
- Endpointy wymagające zalogowania przyjmują nagłówek `Authorization: Bearer <access_token>`.
- Brak, błąd albo wygaśnięcie tokenu daje **401** z jednym z komunikatów:

| `detail` | Znaczenie | Co zrobić |
|---|---|---|
| `Not authenticated` | Brak nagłówka `Authorization` | Zalogować się |
| `Token wygasł` | Access token wygasł | [Odświeżyć token](#odświeżenie-tokenu) |
| `Nieprawidłowy token` | Token uszkodzony albo podrobiony | Zalogować się ponownie |
| `Sesja wygasła` | Sesja wylogowana, wygasła albo konto zbanowane | Zalogować się ponownie |

### Przepływ tokenów

Logowanie (hasłem, przez Google albo GorkaAPI) zwraca parę tokenów:

```json
{
  "access_token": "eyJhbGciOi…",
  "refresh_token": "kX9…",
  "token_type": "bearer",
  "expires_in": 900
}
```

1. Zapisz oba tokeny. Refresh token przechowuj w bezpiecznym magazynie (Keychain / Keystore).
2. Wysyłaj `access_token` w nagłówku `Authorization: Bearer …`.
3. Po **401 `Token wygasł`** wywołaj `POST /api/auth/session_token` z refresh tokenem i ponów żądanie.
4. **Zawsze zapisuj nowy `refresh_token` z odpowiedzi.** Stary przestaje działać od razu.
5. **Odświeżaj token tylko jednym żądaniem naraz.** Jeśli kilka zapytań dostanie 401 jednocześnie, niech czekają na jedno odświeżenie. Ponowne użycie starego refresh tokenu w ciągu 30 sekund daje 401. Po 30 sekundach jest traktowane jako kradzież i **unieważnia całą sesję**.
6. Gdy odświeżenie zwróci 401, sesja się skończyła i trzeba zalogować się ponownie.

### Rejestracja i weryfikacja e-mail

#### `POST /api/auth/register`

```json
{ "email": "jan@example.com", "password": "MocneHaslo123" }
```

Hasło musi mieć od 8 znaków do 72 bajtów. Po rejestracji na podany adres wysyłany jest 6-cyfrowy kod.

| Status | Odpowiedź |
|---|---|
| 200 | `{"register": "Zarejestrowano poprawnie, czekaj na email"}` |
| 409 | `Konto już zarejestrowane i zweryfikowane` |
| 409 | `Konto już zarejestrowane, lecz nie przeszło weryfikacji. Poproś o nowy kod albo zresetuj hasło.` |
| 422 | Zły e-mail albo hasło niespełniające wymagań |

#### `POST /api/auth/verify-email`

```json
{ "email": "jan@example.com", "code": "123456" }
```

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Adres e-mail potwierdzony poprawnie"}` |
| 400 | `Kod nieprawidłowy, wygasł lub został wykorzystany` |

#### `POST /api/auth/register/new-otp`

Wysyła nowy kod weryfikacyjny i unieważnia poprzedni.

```json
{ "email": "jan@example.com" }
```

Zawsze zwraca **200** `{"message": "Jeśli konto istnieje, wysłaliśmy nowy kod"}`, niezależnie od tego, czy konto istnieje. Mail nie jest wysyłany, gdy konto jest już zweryfikowane albo przekroczono [limit](#limity).

### Logowanie

#### `POST /api/auth/login`

```json
{
  "email": "jan@example.com",
  "password": "MocneHaslo123",
  "device_name": "Galaxy S22",
  "device_type": "android"
}
```

Pola `device_name` i `device_type` są opcjonalne i służą tylko do opisu na liście urządzeń (np. `android`, `ios`, `mac`, `windows`).

| Status | Odpowiedź |
|---|---|
| 200 | [Para tokenów](#przepływ-tokenów) |
| 401 | `Niepoprawny login lub hasło`: złe dane, konto nie istnieje albo konto loguje się tylko przez Google |
| 403 | `Wymagana weryfikacja emaila` |
| 403 | `Twoje konto zostało zbanowane` |
| 429 | `Zbyt wiele prób logowania. Spróbuj ponownie później.`, z nagłówkiem `Retry-After` (w sekundach) |

Komunikaty 403 pojawiają się tylko przy poprawnym haśle.

#### `POST /api/auth/google`

```json
{ "id_token": "<ID token z Google Sign-In>", "device_name": "iPhone 15", "device_type": "ios" }
```

Pierwsze logowanie zakłada konto automatycznie, a e-mail od razu jest oznaczony jako zweryfikowany.

| Status | Odpowiedź |
|---|---|
| 200 | [Para tokenów](#przepływ-tokenów) |
| 401 | `Nieprawidłowy token Google` |
| 403 | `Twoje konto zostało zbanowane` |
| 409 | `Konto z tym adresem email już istnieje. Zaloguj się dotychczasową metodą i podepnij konto Google w ustawieniach.` (konto ze zweryfikowanym mailem, do którego nie podpięto tego konta Google) |

### Podpięte konta (ustawienia)

Te endpointy działają w dowolnym [stanie konta](#stan-konta). Odpiąć można tylko Google. GorkaAPI celowo nie, bo jednym kontem szkolnym dałoby się wtedy zweryfikować wiele kont. Po podpięciu nowego konta (Google lub GorkaAPI) właściciel dostaje maila.

#### `GET /api/auth/linked-accounts` 🔒

Zawsze zwraca wszystkie możliwe konta, także niepodpięte:

```json
{
  "has_password": true,
  "accounts": [
    { "provider": "google", "is_linked": true, "can_unlink": true, "email": "jan@gmail.com", "linked_at": "2026-12-22T10:00:00" },
    { "provider": "gorkaapi", "is_linked": false, "can_unlink": false, "email": null, "linked_at": null }
  ]
}
```

`email` to adres u dostawcy: może różnić się od maila konta, a dla GorkaAPI może być `null` mimo podpięcia. O podpięciu decyduje `is_linked`, a przycisk „Odepnij” pokazuj tylko przy `can_unlink`.

Podpinanie:

- `google`: `POST /api/auth/google/link` (niżej),
- `gorkaapi`: `POST /api/auth/gorkaapi/verify`, a po powrocie z przeglądarki `POST /api/auth/gorkaapi/verify/complete` ([GorkaAPI](#gorkaapi)). Konto `unverified` staje się przy tym `verified`.

#### `POST /api/auth/google/link` 🔒

```json
{ "id_token": "<ID token z Google Sign-In>" }
```

Podpina konto Google do konta z nagłówka `Authorization`. Nie zmienia stanu konta. Ponowne podpięcie tego samego konta też zwraca 200.

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Konto Google zostało podpięte"}` |
| 400 | `INVALID_GOOGLE_TOKEN` |
| 409 | `GOOGLE_ALREADY_USED`: to konto Google jest przypisane do innego konta |
| 409 | `GOOGLE_OTHER_LINKED`: do tego konta przypisano już inne konto Google |

#### `DELETE /api/auth/google/link` 🔒

Odpina konto Google i wylogowuje pozostałe urządzenia. Bieżąca sesja zostaje.

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Konto Google zostało odpięte. Pozostałe urządzenia zostały wylogowane."}` |
| 404 | `GOOGLE_NOT_LINKED`: do konta nie jest podpięte Google |
| 409 | `LAST_LOGIN_METHOD`: to jedyny sposób logowania, najpierw trzeba ustawić hasło przez reset hasła |

### GorkaAPI

Logowanie kontem szkolnym przez OIDC, przygotowane pod aplikację React Native. Aplikacja generuje własną parę PKCE (`code_verifier` i `code_challenge` = base64url(SHA-256(verifier)) bez `=`, 43 znaki) i otwiera adres w **przeglądarce systemowej**. Tokeny GorkaAPI nie są nigdzie zapisywane.

#### `GET /api/auth/gorkaapi/login?app_redirect=…&code_challenge=…`

Otwierany w przeglądarce. `app_redirect` musi być dokładnie jednym z `GORKA_APP_REDIRECTS`. Przekierowuje na ekran logowania GorkaAPI, a po nim (`/callback`) z powrotem do aplikacji:

- sukces: `<app_redirect>?code=<jednorazowy kod>` (ważny 2 minuty),
- błąd: `<app_redirect>?error=…`, gdzie `error` to `access_denied` (anulowano), `email_not_verified`, `account_banned` albo `gorkaapi_error`.

Zły `app_redirect`, `code_challenge` albo wygasły link kończą się stroną błędu w przeglądarce.

Pierwsze logowanie zakłada konto. Konto z tym samym mailem (także zweryfikowane) zostaje połączone z GorkaAPI.

#### `POST /api/auth/gorkaapi/token`

```json
{ "code": "<code z deep linku>", "code_verifier": "<weryfikator aplikacji>", "device_name": "iPhone 15", "device_type": "ios" }
```

| Status | Odpowiedź |
|---|---|
| 200 | [Para tokenów](#przepływ-tokenów) |
| 400 | `Kod logowania jest nieprawidłowy albo wygasł` |

#### `POST /api/auth/gorkaapi/verify` 🔒

Weryfikacja już zalogowanego konta (w dowolnym [stanie](#stan-konta)) kontem szkolnym.

```json
{ "app_redirect": "listingapp://auth", "code_challenge": "<challenge aplikacji>" }
```

Zwraca `{"url": "…"}`, który aplikacja otwiera w przeglądarce systemowej. Powrót do aplikacji wygląda jak przy logowaniu (`?code=` albo `?error=`). Zły `app_redirect` lub `code_challenge` daje 422.

#### `POST /api/auth/gorkaapi/verify/complete` 🔒

```json
{ "code": "<code z deep linku>", "code_verifier": "<weryfikator aplikacji>" }
```

Przypina konto GorkaAPI do konta z nagłówka `Authorization`. Mail z GorkaAPI może się różnić od maila konta.

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Konto zweryfikowane przez GorkaAPI", "state": "verified"}`; dla `uncreated_account` stan się nie zmienia, a konto zostanie zweryfikowane po założeniu profilu |
| 400 | `Kod weryfikacji jest nieprawidłowy albo wygasł` (także kod z weryfikacji innego konta) |
| 409 | `GORKAAPI_ALREADY_USED`: to konto GorkaAPI jest przypisane do innego konta |
| 409 | `GORKAAPI_OTHER_LINKED`: do tego konta przypisano już inne konto GorkaAPI |

### Sesja i wylogowanie

#### Odświeżenie tokenu

`POST /api/auth/session_token`, z nagłówkiem `refresh-token: <refresh_token>` i bez body.

| Status | Odpowiedź |
|---|---|
| 200 | Nowa [para tokenów](#przepływ-tokenów) |
| 401 | `Sesja wygasła` |

#### `DELETE /api/auth/logout` 🔒

Wylogowuje bieżące urządzenie. Zwraca `{"message": "Wylogowano"}`.

#### `DELETE /api/auth/logout/device` 🔒

Wylogowuje inne własne urządzenie. Id sesji (pole `id` z `GET /api/user/devices`) podaje się w nagłówku `session-id`.

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Urządzenie wylogowane"}` |
| 404 | `Nie znaleziono aktywnej sesji`: sesja nie istnieje, jest już wylogowana albo należy do kogoś innego |

### Reset hasła

#### `POST /api/auth/reset-password`

```json
{ "email": "jan@example.com" }
```

Wysyła kod do zmiany hasła. Zawsze zwraca **200** `{"message": "Jeśli konto istnieje, wysłaliśmy nowy kod"}`.

#### `POST /api/auth/reset-password/verify`

```json
{ "email": "jan@example.com", "code": "123456", "new_password": "NoweHaslo456" }
```

| Status | Odpowiedź |
|---|---|
| 200 | `{"message": "Hasło zostało zmienione. Zaloguj się ponownie."}` |
| 400 | `Kod nieprawidłowy, wygasł lub został wykorzystany` |
| 422 | Hasło niespełniające wymagań |

Po zmianie hasła **wszystkie sesje użytkownika są wylogowane**, a adres e-mail zostaje oznaczony jako zweryfikowany. Reset pozwala też ustawić hasło na koncie założonym przez Google.

### Stan konta

Pole `users.state` mówi, czy konto może korzystać z aplikacji:

| Stan | Znaczenie |
|---|---|
| `uncreated_account` | Nowe konto bez profilu |
| `unverified` | Profil założony, tożsamość czeka na potwierdzenie |
| `verified` | Konto zweryfikowane |
| `admin` | Administrator |

Endpointy dla zweryfikowanych kont przy stanie `uncreated_account` albo `unverified` zwracają **403** z `detail` w postaci `{"code": "ACCOUNT_NOT_CREATED" | "ACCOUNT_NOT_VERIFIED", "message": "…"}`. Konto staje się `verified` po założeniu profilu, gdy mail jest w domenie `EMAIL_WITH_AUTO_VERIFY` albo przypięto już GorkaAPI, albo później przez [weryfikację GorkaAPI](#post-apiauthgorkaapiverify-).

### Użytkownik

Wszystkie endpointy w tej sekcji wymagają zalogowania (🔒). `/class` i `/profile` działają w każdym stanie konta, pozostałe wymagają stanu `verified` lub `admin`.

#### `GET /api/user/class` 🔒

Lista klas do wyboru przy zakładaniu profilu: `[{"id": 1, "name": "1A"}, …]`.

#### `POST /api/user/profile` 🔒

```json
{ "username": "jan.kowalski", "first_name": "Jan", "last_name": "Kowalski", "class_id": 1 }
```

`username`: 3–50 znaków, litery, cyfry, `_`, `.` i `-` (wielkość liter nie ma znaczenia przy unikalności).

| Status | Odpowiedź |
|---|---|
| 201 | Dane profilu z polem `state` (`verified` albo `unverified`) |
| 409 | `PROFILE_EXISTS`: profil już założony |
| 409 | `USERNAME_TAKEN`: nazwa zajęta |
| 422 | `CLASS_NOT_FOUND` albo błędne dane |

#### `GET /api/user/me` 🔒

```json
{
  "id": "6f1c…",
  "email": "jan@example.com",
  "username": "jan.nowak",
  "first_name": "Jan",
  "last_name": "Nowak",
  "class_name": "1A",
  "avatar_url": "/media/avatars/3f2a….webp"
}
```

`class_name` i `avatar_url` mogą być `null`. Konto bez profilu ma `null` we wszystkich polach poza `id` i `email`.

#### `GET /api/user/devices` 🔒

Lista sesji użytkownika, od ostatnio używanej:

```json
[
  {
    "device_type": "android",
    "device_name": "Galaxy S22",
    "id": "a3b9…",
    "is_this_device": true,
    "is_logged_out": false,
    "last_used_at": "2026-12-19T17:42:10.123000"
  }
]
```

`is_logged_out` jest `true` dla sesji wylogowanych albo wygasłych. Takie sesje znikają z listy po 30 dniach.

#### `GET /api/user/{user_id}` 🔒

Publiczny profil innego użytkownika, bez adresu e-mail, imienia i nazwiska. Jego ogłoszenia zwraca `GET /api/listing?user_id={user_id}`:

```json
{
  "id": "6f1c…",
  "created_at": "2026-11-02T09:15:00.000000",
  "username": "jan.nowak",
  "class_name": "1A",
  "avatar_url": null,
  "is_blocked": false
}
```

Gdy użytkownik nie istnieje albo jest zbanowany, zwraca 404 `Nie znaleziono użytkownika`.

### Czat

Rozmowa kupującego z autorem ogłoszenia, jedna na parę (ogłoszenie, kupujący). Wysyłanie i pobieranie idzie przez REST, a WebSocket `/api/chat/ws` tylko powiadamia o nowych wiadomościach i odczytaniu. Pełny opis endpointów, zdarzeń i kodów zamknięcia, razem z instrukcją dla frontendu: [`chat/prompt.md`](chat/prompt.md).

- Rozmowę widzą tylko jej dwie strony. Administrator widzi ją wyłącznie po zgłoszeniu przez uczestnika i tylko do chwili zgłoszenia.
- Po wylogowaniu, banie albo utracie weryfikacji gniazdo nie dostaje już zdarzeń i jest zamykane.
- Rejestr połączeń jest w pamięci procesu: **przy kilku workerach powiadomienia na żywo nie dotrą do wszystkich** (wiadomości i tak są w bazie). Wtedy potrzebny jest np. Redis.
- Reverse proxy musi przepuszczać WebSocket (w nginx nagłówki `Upgrade` i `Connection`).

### Blokowanie i zgłaszanie

| Endpoint | Opis |
|---|---|
| `PUT` / `DELETE /api/user/{id}/block` 🔒 | Zablokowanie i odblokowanie, 204. Po blokadzie żadna ze stron nie napisze do drugiej; ogłoszenia pozostają widoczne |
| `GET /api/user/blocked` 🔒 | Zablokowane osoby: `[{id, username, avatar_url, blocked_at}]` |
| `POST /api/report` 🔒 | Zgłoszenie do administracji, 201 |

Zgłoszenie zawiera dokładnie jedno z `user_id`, `listing_id`, `conversation_id` oraz `reason` (`spam`, `scam`, `harassment`, `inappropriate`, `other`) i opcjonalny `description` (do 1000 znaków, wymagany przy `other`). Błędy: 404 dla rzeczy niewidocznych dla zgłaszającego, 409 `CANNOT_REPORT_SELF` i `ALREADY_REPORTED`, 429 `TOO_MANY_REPORTS` (10 na godzinę).

### Panel administracyjny

Wszystkie endpointy `/api/admin/*` poza logowaniem wymagają konta w stanie `admin` (🔒). Inne konta dostają **403** `NOT_ADMIN`. Stan jest sprawdzany w bazie przy każdym żądaniu, więc odebranie roli działa od razu. Token odświeża się i unieważnia tak samo jak w aplikacji: `POST /api/auth/session_token` i `DELETE /api/auth/logout`.

Pierwszego administratora ustawia się ręcznie w bazie (konto musi mieć hasło, można je ustawić przez reset hasła):

```sql
UPDATE users SET state = 'admin' WHERE email = 'admin@example.com';
```

| Endpoint | Opis |
|---|---|
| `POST /api/admin/login` | Body, limity i odpowiedzi jak w `POST /api/auth/login`, dodatkowo 403 `NOT_ADMIN` przy poprawnym haśle do zwykłego konta |
| `GET /api/admin/stats` | Liczba użytkowników według stanu, zbanowanych i ogłoszeń według statusu |
| `GET /api/admin/users` | Lista; parametry `q` (mail, nick, imię, nazwisko), `state`, `banned`, `limit`, `offset` |
| `POST /api/admin/users` | Nowe konto z profilem: `email`, `username`, `first_name`, `last_name`, opcjonalnie `class_id` i `state` (domyślnie `verified`) |
| `GET /api/admin/users/{id}` | Szczegóły, przypięte konta OAuth, liczba ogłoszeń i aktywnych sesji |
| `PUT /api/admin/users/{id}/state` | `{"state": "verified" \| "unverified" \| "admin"}`: weryfikacja, jej cofnięcie, nadanie i odebranie roli |
| `PUT` / `DELETE /api/admin/users/{id}/ban` | Ban (wylogowuje wszystkie urządzenia) i jego zdjęcie, 204 |
| `DELETE /api/admin/users/{id}/sessions` | Wylogowanie ze wszystkich urządzeń, 204 |
| `GET /api/admin/listings` | Ogłoszenia w każdym statusie; parametry `status`, `user_id`, `q`, `sort` (`newest` / `oldest`), `limit`, `offset` |
| `GET /api/admin/listings/{id}` | Szczegóły z autorem, zdjęciami, filtrami i notatką z weryfikacji |
| `PUT /api/admin/listings/{id}/verdict` | `{"status": "accepted" \| "rejected", "note": "…", "updated_at": "…"}`, w każdym statusie; `note` jest wymagane przy odrzuceniu |
| `DELETE /api/admin/listings/{id}` | Usuwa ogłoszenie ze zdjęciami, 204 |
| `GET /api/admin/reports` | Zgłoszenia; parametry `status` (`open` / `resolved` / `dismissed`), `target_type` (`user` / `listing` / `conversation`), `user_id` (zgłoszona osoba), `sort` (`newest` / `oldest`), `limit`, `offset` |
| `GET /api/admin/reports/{id}` | Jedno zgłoszenie |
| `GET /api/admin/reports/{id}/messages` | Wiadomości zgłoszonej rozmowy, tylko do chwili zgłoszenia; `limit`, `before` |
| `PUT /api/admin/reports/{id}/status` | `{"status": "resolved" \| "dismissed" \| "open", "note": "…"}` |
| `GET` / `POST /api/admin/categories` | Płaska lista; nowa kategoria: `name`, opcjonalnie `parent_id` i `filter_ids` |
| `PATCH` / `DELETE /api/admin/categories/{id}` | Zmiana nazwy (`{"name"}`), usunięcie pustej kategorii bez podkategorii |
| `PUT /api/admin/categories/{id}/filters` | `{"filter_ids": […]}` zastępuje własne filtry kategorii; `?force=true` |
| `GET` / `POST /api/admin/filters` | Lista; nowy filtr: `name`, `definition` |
| `PATCH` / `DELETE /api/admin/filters/{id}` | Zmiana `name` i/lub `definition`, usunięcie; `?force=true` |

- Listy zwracają `{"items": […], "next_offset": 20}`; `next_offset` to `null` na ostatniej stronie.
- **Nowe konto nie ma hasła.** Użytkownik dostaje maila z instrukcją i ustawia je przez [reset hasła](#reset-hasła), co potwierdza też adres.
- **`updated_at` w decyzji** trzeba przepisać bez zmian ze szczegółów ogłoszenia. Jeśli ogłoszenie zmieniło się w międzyczasie, odpowiedź to 409 `LISTING_CHANGED`.
- **Definicja filtra** to `{"type": "select", "options": ["S", "M"]}`, `{"type": "range", "unit": "cm", "min": 0, "max": 100}` (wszystko poza `type` opcjonalne) albo `{"type": "boolean"}`. Podkategorie dziedziczą filtry.
- **`FILTER_IN_USE`**: zmiana skasowałaby wartości filtrów w `listing_count` ogłoszeniach. Nic się nie zmienia, dopóki żądanie nie zostanie powtórzone z `?force=true`.
- Decyzja administratora ma pierwszeństwo przed trwającą weryfikacją AI. Edycja ogłoszenia przez autora zaczyna weryfikację od nowa, także po odrzuceniu.

| Status | Kod błędu |
|---|---|
| 404 | `USER_NOT_FOUND`, `LISTING_NOT_FOUND`, `REPORT_NOT_FOUND`, `CATEGORY_NOT_FOUND`, `FILTER_NOT_FOUND` |
| 409 | `EMAIL_TAKEN`, `USERNAME_TAKEN`, `LISTING_CHANGED`, `CATEGORY_EXISTS`, `FILTER_EXISTS`, `FILTER_IN_USE` |
| 409 | `CATEGORY_HAS_LISTINGS`: kategorii z ogłoszeniami nie można usunąć ani dodać do niej podkategorii; `CATEGORY_HAS_CHILDREN`: najpierw usuń podkategorie |
| 409 | `NOT_A_CONVERSATION`: zgłoszenie nie dotyczy rozmowy |
| 409 | `PROFILE_NOT_CREATED`: nie można zmienić stanu konta bez profilu |
| 409 | `CANNOT_MODIFY_SELF`: nie można zbanować siebie ani zmienić własnego stanu |
| 422 | `CLASS_NOT_FOUND` albo błędne dane |

### Limity

| Co | Limit | Skutek przekroczenia |
|---|---|---|
| Próby logowania z jednego IP | 30 na minutę | 429 |
| Nieudane logowania na ten sam e-mail z tego samego IP | 5 na 15 minut | 429 (nawet przy dobrym haśle) |
| Wysyłka kodu OTP | 1 na 60 sekund i 5 na godzinę (na konto i cel) | Mail nie zostaje wysłany, odpowiedź bez zmian |
| Próby wpisania kodu OTP | 5 na kod | Kod przestaje działać, trzeba poprosić o nowy |
| Ważność kodu OTP | 10 minut | |
| Ważność access tokenu | 15 minut | 401 `Token wygasł` |
| Ważność sesji (refresh tokenu) | 30 dni od ostatniego odświeżenia | 401 `Sesja wygasła` |

Limity logowania są liczone w pamięci procesu, więc zerują się po restarcie serwera. Przy kilku workerach każdy liczy osobno.

## Baza danych

Schemat jest w [`schema.sql`](schema.sql). Wszystkie identyfikatory to UUID, a wszystkie daty zapisywane są w UTC.

| Tabela | Zawartość |
|---|---|
| `users` | Konta: e-mail, hash hasła (`NULL` dla kont tylko przez OAuth), weryfikacja maila (`is_active`), ban (`is_banned`), stan konta (`state`) |
| `oauth_accounts` | Powiązania kont z dostawcami logowania (Google, GorkaAPI) |
| `oauth_login_requests` | Trwające logowania i weryfikacje przez GorkaAPI (`purpose` = `login` / `link`): hash `state`, PKCE, jednorazowy kod dla aplikacji |
| `otp_codes` | Hashe kodów OTP z celem (`register`, `reset_password`), licznikiem prób i datą ważności |
| `sessions` | Sesje urządzeń: hash bieżącego i poprzedniego refresh tokenu, opis urządzenia, IP, daty |
| `classes`, `profiles` | Klasy i profile użytkowników (1:1 z `users`) |
| `conversations`, `messages` | Czat: rozmowy (z ostatnio przeczytaną wiadomością każdej strony) i wiadomości |
| `user_blocks`, `reports` | Blokady między użytkownikami i zgłoszenia do administracji |
| `categories`, `listings`, `listing_images`, `filters`, `listing_filters` | Ogłoszenia (w przygotowaniu) |

Schemat w Dockerze importuje się tylko przy pierwszym utworzeniu wolumenu. Zmiany z [`db-docker/migrations/`](db-docker/migrations) wprowadza się w istniejącej bazie ręcznie, w tej kolejności:

```sh
docker exec -i db-docker-mysql-1 mysql -uapp -ppassword listing_app < db-docker/migrations/2026-12-22-chat.sql
docker exec -i db-docker-mysql-1 mysql -uapp -ppassword listing_app < db-docker/migrations/2026-12-22-reports.sql
```

Można też odtworzyć wolumen poleceniem `docker compose -f db-docker/docker-compose.yml down -v`, które **kasuje dane**.
