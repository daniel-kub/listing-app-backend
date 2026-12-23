# Instalacja i wdrożenie

Od pustego komputera do działającego API, a potem na Railway. Opis endpointów jest w [`README.md`](README.md), a plany na później w [`future.md`](future.md).

- [Szybki start](#szybki-start)
- [1. Wymagania](#1-wymagania)
- [2. Kod i zależności](#2-kod-i-zależności)
- [3. Baza danych](#3-baza-danych)
- [4. Usługi zewnętrzne](#4-usługi-zewnętrzne)
- [5. Plik `.env`](#5-plik-env)
- [6. Uruchomienie](#6-uruchomienie)
- [7. Pierwszy administrator](#7-pierwszy-administrator)
- [8. Weryfikacja ogłoszeń przez AI](#8-weryfikacja-ogłoszeń-przez-ai)
- [9. Testy](#9-testy)
- [10. Wdrożenie na Railway](#10-wdrożenie-na-railway)
- [11. Aktualizacja istniejącej instalacji](#11-aktualizacja-istniejącej-instalacji)
- [12. Typowe problemy](#12-typowe-problemy)

## Szybki start

```sh
git clone https://github.com/daniel-kub/listing-app-backend.git
cd listing-app-backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
docker compose -f db-docker/docker-compose.yml up -d --wait mysql
cp .env.example .env        # uzupełnij według punktu 5
.venv/bin/fastapi dev main.py
```

## 1. Wymagania

- Python 3.10 lub nowszy (projekt jest rozwijany na 3.14)
- Docker z Docker Compose: lokalna baza i testy
- Git
- Node.js: tylko do wdrożenia na Railway

## 2. Kod i zależności

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`requirements.txt` zawiera tylko bezpośrednie zależności, resztę dociąga pip.

## 3. Baza danych

### W Dockerze (zalecane)

```sh
docker compose -f db-docker/docker-compose.yml up -d --wait mysql   # start
docker compose -f db-docker/docker-compose.yml stop mysql           # zatrzymanie, dane zostają
```

Baza `listing_app` działa na `127.0.0.1:3306` (użytkownik `app`, hasło `password`). `schema.sql` importuje się sam, ale **tylko przy pierwszym utworzeniu wolumenu**. Późniejsze zmiany opisuje [punkt 11](#11-aktualizacja-istniejącej-instalacji).

### Własny MySQL 8

Utwórz pustą bazę i załaduj schemat:

```sh
mysql -u <użytkownik> -p listing_app < schema.sql
```

Aplikacja łączy się zawsze z portem 3306.

## 4. Usługi zewnętrzne

| Usługa | Po co | Czy wymagana |
|---|---|---|
| Resend albo SMTP | Kody do rejestracji, resetu hasła i usunięcia konta | Tak, jedno z nich |
| Google | Logowanie przez Google | Zmienna wymagana; bez prawdziwego ID nie działa tylko to logowanie |
| GorkaAPI | Logowanie i weryfikacja kontem szkolnym | Zmienne wymagane; bez prawdziwych danych nie działa tylko GorkaAPI |
| Claude API | Weryfikacja ogłoszeń | Tylko przy `AI_VERIFICATION_MODE=true` |
| Firebase | Powiadomienia push na Androidzie | Nie |

**Resend.** Dodaj i zweryfikuj własną domenę w [panelu Resend](https://resend.com/domains) (rekordy DNS), utwórz klucz API i wpisz go do `RESEND_API_KEY`, a adres w tej domenie do `EMAIL_FROM`. Adres `@gmail.com` nie zadziała. Bez domeny można tylko testować: z `EMAIL_FROM=onboarding@resend.dev` maile dochodzą wyłącznie na adres właściciela konta Resend.

**SMTP.** Używane, gdy `RESEND_API_KEY` jest pusty. Potrzebny jest host, login, hasło i port 465 (SSL) albo 587 (STARTTLS). Przy Gmailu użyj `smtp.gmail.com` i hasła aplikacji, a nie zwykłego hasła do konta.

**Google.** W Google Cloud Console utwórz identyfikatory klienta OAuth dla platform, z których korzysta aplikacja, i wpisz je do `GOOGLE_CLIENT_IDS` po przecinku. Backend sprawdza pole `aud` tokenu, więc musi tam być ID, którego używa aplikacja (zwykle to typu „Web”).

**GorkaAPI.** W [panelu GorkaAPI](https://gorkaapi.pl/dev/apps) utwórz klienta i dodaj adres callbacku:

- lokalnie `http://localhost:8000/api/auth/gorkaapi/callback`,
- na produkcji `https://<domena>/api/auth/gorkaapi/callback`.

`GORKA_REDIRECT_URI` musi być co do znaku taki sam jak w panelu. Przy `localhost` logowanie zadziała w przeglądarce na tym samym komputerze, ale nie na fizycznym telefonie.

**Claude API.** Klucz utworzysz w [Claude Console](https://platform.claude.com). Konto musi mieć środki. Szczegóły są w [punkcie 8](#8-weryfikacja-ogłoszeń-przez-ai).

**Firebase.** Ustawienia projektu → Konta usługi → wygeneruj nowy klucz prywatny. Całą treść pliku JSON wpisz do `FCM_SERVICE_ACCOUNT` w jednej linii i w apostrofach. Samego pliku nie dodawaj do repozytorium (`.gitignore` pomija `*firebase-adminsdk*.json`).

## 5. Plik `.env`

```sh
cp .env.example .env
```

Brak wymaganej zmiennej zatrzymuje start z komunikatem, której brakuje.

| Zmienna | Opis |
|---|---|
| `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_DB` | Połączenie z MySQL; dla Dockera: `127.0.0.1`, `app`, `password`, `listing_app` |
| `RESEND_API_KEY` | Klucz API Resend; pusty oznacza wysyłkę przez SMTP |
| `EMAIL_FROM` | Adres nadawcy w domenie zweryfikowanej w Resend; wymagany z `RESEND_API_KEY` |
| `EMAIL_SMTP` | Host SMTP (zmienne SMTP są wymagane tylko bez `RESEND_API_KEY`), np. `smtp.gmail.com` |
| `EMAIL_PORT` | `465` albo `587` |
| `EMAIL_NAME` | Login SMTP, jednocześnie adres nadawcy |
| `EMAIL_PASSWORD` | Hasło SMTP |
| `EMAIL_WITH_AUTO_VERIFY` | Domena bez `@`, np. szkolna: konta z takim mailem są weryfikowane od razu po założeniu profilu |
| `JWT_SECRET`, `OTP_SECRET` | Dwa różne sekrety, każdy min. 32 znaki |
| `GOOGLE_CLIENT_IDS` | Client ID Google, rozdzielone przecinkami |
| `OAUTH_PROVIDER` | Dostawca, którego podpięte konto daje automatyczną weryfikację: `gorkaapi` |
| `GORKA_CLIENT_ID`, `GORKA_CLIENT_SECRET` | Dane klienta GorkaAPI; sekret nigdy nie trafia do aplikacji mobilnej |
| `GORKA_REDIRECT_URI` | Callback backendu zarejestrowany w GorkaAPI |
| `GORKA_APP_REDIRECTS` | Dozwolone deep linki aplikacji, rozdzielone przecinkami, np. `listingapp://auth` |
| `UPLOAD_DIR` | Katalog na zdjęcia, np. `uploads` |
| `AI_VERIFICATION_MODE` | `true`: nowe ogłoszenia sprawdza AI; `false`: są akceptowane od razu |
| `ANTHROPIC_API_KEY` | Klucz Claude API, wymagany tylko przy `AI_VERIFICATION_MODE=true` |
| `FCM_SERVICE_ACCOUNT` | Opcjonalny JSON konta usługi Firebase; pusty wyłącza push |

Sekret wygenerujesz tak (uruchom dwa razy):

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Zmiana `JWT_SECRET` unieważnia access tokeny (aplikacja odświeży je sama), a zmiana `OTP_SECRET` wysłane, niewykorzystane kody.

## 6. Uruchomienie

```sh
.venv/bin/fastapi dev main.py                  # praca lokalna, z przeładowaniem
.venv/bin/fastapi dev main.py --host 0.0.0.0   # dostęp z telefonu w tej samej sieci
.venv/bin/fastapi run main.py                  # produkcja
```

API działa pod `http://localhost:8000`, a dokumentacja Swagger pod `http://localhost:8000/docs`.

- **Telefon:** `localhost` oznacza tam telefon. Użyj adresu IP komputera, a w emulatorze Androida `10.0.2.2`.
- **Reverse proxy:** ustaw `FORWARDED_ALLOW_IPS` na adres proxy. Bez tego limity logowania widzą IP proxy. Nie ustawiaj `*`, gdy serwer jest dostępny też z pominięciem proxy. Proxy musi przepuszczać WebSocket (`Upgrade` i `Connection`).
- **Jeden proces:** limity i połączenia czatu są w pamięci, więc nie uruchamiaj kilku workerów.

## 7. Pierwszy administrator

Zarejestruj zwykłe konto z hasłem, załóż profil i zmień stan w bazie:

```sql
UPDATE users SET state = 'admin' WHERE email = 'admin@example.com';
```

Kolejnych administratorów można już dodać w panelu.

## 8. Weryfikacja ogłoszeń przez AI

1. Ustaw `ANTHROPIC_API_KEY` i `AI_VERIFICATION_MODE=true`.
2. Przejrzyj i dostosuj zasady w [`verification/terms.md`](verification/terms.md). Model ocenia ogłoszenia tylko na ich podstawie. Plik jest czytany przy każdej weryfikacji.
3. Uruchom serwer. Weryfikacja działa w tle, osobny cron nie jest potrzebny.

Claude Haiku dostaje nazwę, cenę, opis, kategorię, filtry i zdjęcia, bez danych autora. Zwraca `{"accepted": true, "note": null}` albo `{"accepted": false, "note": "powód"}`. Notatkę widzi administrator w szczegółach ogłoszenia.

- Gdy API nie odpowiada, nie ma środków albo klucz jest zły, ogłoszenia czekają w `pending`, a w logu jest `Claude API niedostępne`.
- Gdy model trzy razy nie wyda decyzji o konkretnym ogłoszeniu, zostaje ono w `pending` do decyzji administratora.
- **Przełączenie na `false` i restart akceptuje wszystkie czekające ogłoszenia**, także niesprawdzone.
- Treść i zdjęcia ogłoszeń trafiają do Anthropic. Napisz o tym w polityce prywatności.

## 9. Testy

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

Potrzebny jest Docker. Testy same uruchamiają i usuwają osobną bazę na porcie 3307, nie czytają `.env`, nie wysyłają maili i nie łączą się z internetem. **Testy kasują dane z bazy na tym porcie.** Gdy jest zajęty, użyj `TEST_DB_PORT=3308 .venv/bin/pytest`.

## 10. Wdrożenie na Railway

Środowisko (API, MySQL, wolumen na zdjęcia) opisuje [`.railway/railway.ts`](.railway/railway.ts).

> **E-maile idą przez Resend.** Na planach Free, Trial i Hobby Railway blokuje SMTP. Resend wymaga zweryfikowanej domeny.

Kod musi być na `main` w GitHubie, a Railway mieć dostęp do repozytorium.

```sh
npm i -g @railway/cli
npm install --prefix .railway
railway login
railway init                 # nowy, pusty projekt
railway config plan          # podgląd zmian
railway config apply         # tworzy usługi
railway domain --service listing-app-backend # publiczny adres
```

1. W panelu Railway (usługa `listing-app-backend` → Variables) ustaw `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_WITH_AUTO_VERIFY`, `GOOGLE_CLIENT_IDS`, `GORKA_CLIENT_ID` i `GORKA_CLIENT_SECRET`. Bez nich pierwszy start się nie powiedzie.
2. Opcjonalnie dodaj `FCM_SERVICE_ACCOUNT` (treść pliku JSON, bez apostrofów).
3. W panelu GorkaAPI dodaj produkcyjny callback.
4. Wdróż usługę ponownie i otwórz `https://<domena>/docs`.

Resztę zmiennych ustawia plik, a `JWT_SECRET` i `OTP_SECRET` losuje Railway.

**Weryfikacja AI jest tam wyłączona.** Żeby ją włączyć, ustaw w panelu `ANTHROPIC_API_KEY`, zmień w `railway.ts` `AI_VERIFICATION_MODE` na `"true"` i uruchom `railway config apply`.

- Push na `main` wdraża kod. Zmiany w `railway.ts` wchodzą dopiero po `railway config apply`.
- Zasób albo zmienna, której nie ma w pliku, zostanie usunięta. Zawsze przejrzyj `railway config plan`.
- `init_db.py` ładuje `schema.sql` do pustej bazy. Gdy brakuje części tabel, zatrzymuje wdrożenie; wtedy uruchom migracje.
- Usługa musi mieć jedną instancję, a przez wolumen każde wdrożenie to krótka przerwa.

## 11. Aktualizacja istniejącej instalacji

```sh
git pull
.venv/bin/pip install -r requirements.txt
```

Porównaj `.env` z `.env.example`, a potem uruchom po kolei te migracje, których baza jeszcze nie ma:

```sh
docker exec -i db-docker-mysql-1 mysql -uapp -ppassword listing_app < db-docker/migrations/2026-12-22-chat.sql
docker exec -i db-docker-mysql-1 mysql -uapp -ppassword listing_app < db-docker/migrations/2026-12-22-reports.sql
docker exec -i db-docker-mysql-1 mysql -uapp -ppassword listing_app < db-docker/migrations/2026-12-23-chat-images-push.sql
```

Na innym serwerze załaduj te same pliki klientem `mysql`. Przed migracją produkcji zrób kopię bazy.

Lokalną bazę można też odtworzyć od zera poleceniem `docker compose -f db-docker/docker-compose.yml down -v`, które **kasuje wszystkie dane**.

## 12. Typowe problemy

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| `Brak wymaganej zmiennej środowiskowej …` | Uzupełnij ją w `.env`; `ANTHROPIC_API_KEY` tylko przy włączonej weryfikacji AI |
| `Can't connect to MySQL server` | Baza nie działa albo dopiero startuje: uruchom ją z `--wait` |
| `Table … doesn't exist` | Brakuje migracji, patrz punkt 11 |
| Maile nie dochodzą | Sprawdź log serwera; Resend wymaga zweryfikowanej domeny w `EMAIL_FROM`, Gmail hasła aplikacji, a SMTP na Railway planu Pro |
| `Nieprawidłowy token Google` | W `GOOGLE_CLIENT_IDS` nie ma ID, którego używa aplikacja |
| „Nieznany adres powrotu do aplikacji” | Deep link nie jest co do znaku wpisany w `GORKA_APP_REDIRECTS` |
| Ogłoszenia stoją w `pending` | Szukaj w logu `Claude API niedostępne`; po trzech próbach decyduje administrator |
| Telefon nie widzi API | Uruchom z `--host 0.0.0.0` i użyj IP komputera |
| Przeglądarka blokuje żądania (CORS) | Backend nie ma CORS: strona i API muszą być pod jedną domeną (proxy) |
