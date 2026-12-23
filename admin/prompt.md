# Prompt: panel administracyjny Listing App

Zbuduj kompletną, działającą aplikację webową: panel administracyjny szkolnego serwisu z ogłoszeniami. Backend już istnieje i **nie wolno go zmieniać**. Cały kontrakt API jest opisany niżej. Nie wymyślaj endpointów ani pól, których tu nie ma; jeśli czegoś brakuje, wypisz to na końcu pracy.

## 1. Stack i zasady ogólne

- React + TypeScript (`strict`) + Vite, React Router, TanStack Query, Tailwind CSS. Formularze: React Hook Form + Zod.
- Interfejs w całości **po polsku**. Kod i nazwy w kodzie po angielsku.
- Używany głównie na komputerze, ale ma działać też na telefonie. Tryb jasny i ciemny według ustawień systemu.
- Wygląd narzędzia do pracy: czytelne tabele, wyraźne statusy, mało ozdób. Kolor akcentu `#4f46e5`.
- Dostępność: obsługa klawiaturą, widoczny focus, etykiety pól, status oznaczony tekstem, a nie samym kolorem.
- Filtry, wyszukiwanie i strona listy trzymane w adresie URL, żeby działał przycisk „wstecz” i odświeżenie.

### Połączenie z backendem

- Backend lokalnie: `http://localhost:8000`. **Nie ma skonfigurowanego CORS**, więc przeglądarka nie może wołać go bezpośrednio z innego adresu.
- Aplikacja używa wyłącznie ścieżek względnych (`/api/...`, `/media/...`). W Vite ustaw proxy dla `/api` i `/media` na adres ze zmiennej `BACKEND_URL` (domyślnie `http://localhost:8000`).
- Na produkcji panel i API mają działać pod jedną domeną przez reverse proxy. Dodaj w README przykład konfiguracji nginx, z fallbackiem SPA na `index.html`.

## 2. Logowanie i sesja

### `POST /api/admin/login` (bez tokenu)

```json
{ "email": "admin@example.com", "password": "…", "device_name": "Chrome na macOS", "device_type": "web" }
```

`device_name` (maks. 100 znaków) i `device_type` (maks. 30) są opcjonalne. Odpowiedź 200:

```json
{ "access_token": "eyJ…", "refresh_token": "cPJ…", "token_type": "bearer", "expires_in": 900 }
```

| Status | `detail` | Co pokazać |
|---|---|---|
| 401 | `"Niepoprawny login lub hasło"` | Błąd pod formularzem; **nie** próbuj odświeżać tokenu |
| 403 | `{"code": "NOT_ADMIN", "message": "…"}` | To konto nie ma uprawnień administratora |
| 403 | tekst (konto zbanowane albo niepotwierdzony e-mail) | Tekst z odpowiedzi |
| 429 | tekst + nagłówek `Retry-After` w sekundach | Zablokuj przycisk i pokaż odliczanie |

### Pozostałe żądania

Każde wymaga nagłówka `Authorization: Bearer <access_token>`.

- **Odświeżenie:** `POST /api/auth/session_token`, bez body, z nagłówkiem `refresh-token: <refresh_token>`. Zwraca nową parę tokenów w tym samym formacie albo 401.
- **Wylogowanie:** `DELETE /api/auth/logout` z Bearerem. Wyczyść tokeny i cache zapytań, nawet gdy żądanie się nie powiedzie.
- **Zalogowany admin:** `GET /api/user/me` → `{id, email, username, first_name, last_name, class_name, avatar_url}`. Wszystko poza `id` i `email` może być `null`.

### Odświeżanie tokenu (najłatwiej tu o błąd)

1. Access token żyje 15 minut. Po 401 na zwykłym żądaniu odśwież token i ponów to żądanie **raz**.
2. Refresh token jest jednorazowy: po każdym odświeżeniu zapisz nową parę.
3. **Równolegle może trwać tylko jedno odświeżenie.** Pozostałe żądania czekają na jego wynik. Użycie starego refresh tokenu po ponad 30 sekundach backend uznaje za kradzież i unieważnia całą sesję.
4. Dotyczy to też kilku kart przeglądarki. Tokeny trzymaj w `localStorage`, a odświeżanie zamknij w `navigator.locks.request(...)`; po wejściu do blokady sprawdź, czy inna karta nie zapisała już nowszej pary.
5. 401 przy odświeżeniu kończy sesję: wyczyść tokeny i przejdź do logowania z komunikatem „Sesja wygasła”. Błąd sieci sesji nie kończy.
6. 403 `NOT_ADMIN` na dowolnym żądaniu oznacza odebraną rolę: wyloguj i pokaż komunikat.

Tokenów nie zapisuj w URL ani w logach. Treści od użytkowników (nazwy, opisy, notatki) renderuj wyłącznie jako tekst, nigdy przez `dangerouslySetInnerHTML`.

## 3. Konwencje API

**Błędy** mają pole `detail` w jednej z trzech postaci. Napisz jedną funkcję, która obsługuje wszystkie:

```jsonc
{ "detail": "Sesja wygasła" }                                             // tekst
{ "detail": { "code": "EMAIL_TAKEN", "message": "Konto z tym…" } }        // błąd z kodem
{ "detail": [ { "loc": ["body", "email"], "msg": "…", "type": "…" } ] }   // walidacja, zawsze 422
```

Logikę opieraj na `code`, a użytkownikowi pokazuj `message`. Komunikaty walidacji (`msg`) bywają po angielsku: przypisz je do pól po `loc` i pokaż własny polski tekst.

**Listy** zwracają `{ "items": […], "next_offset": 20 }`. `next_offset` to `null` na ostatniej stronie. API nie podaje łącznej liczby wyników, więc użyj przycisków „Poprzednia” i „Następna”. `limit`: 1–100, domyślnie 20.

**Daty** są w UTC, ale **bez** `Z` na końcu (`"2026-12-22T15:22:55.436000"`). Do wyświetlenia dodaj `Z` i pokaż czas lokalny w formacie polskim.

**Zdjęcia** to ścieżki względne (`/media/listings/….webp`), dostępne bez tokenu.

**Ceny** są liczbami (`10.5`); formatuj jako PLN przez `Intl.NumberFormat("pl-PL")`.

**204** nie ma body, więc nie parsuj go jako JSON.

## 4. Typy

```ts
type UserState = "uncreated_account" | "unverified" | "verified" | "admin";
type AssignableState = Exclude<UserState, "uncreated_account">;
type ListingStatus = "pending" | "processing" | "accepted" | "rejected";

interface Page<T> { items: T[]; next_offset: number | null }

interface User {
  id: string;
  email: string;
  state: UserState;
  is_active: boolean;          // false = adres e-mail niepotwierdzony, nie można się zalogować
  is_banned: boolean;
  created_at: string;
  username: string | null;     // null w polach profilu = brak profilu
  first_name: string | null;
  last_name: string | null;
  class_id: number | null;
  class_name: string | null;
  avatar_url: string | null;
}

interface UserDetails extends User {
  listing_count: number;
  active_sessions: number;
  oauth_accounts: { provider: string; provider_email: string | null }[];  // "google", "gorkaapi"
}

interface ListingBase {
  id: string;
  name: string;
  price: number;
  status: ListingStatus;
  verification_note: string | null;
  verification_attempts: number;
  created_at: string;
  updated_at: string;
  category_id: number;
  category_name: string;
  author: { id: string; email: string; username: string | null; is_banned: boolean };
}

interface ListingItem extends ListingBase { main_image: string | null }

interface ListingDetails extends ListingBase {
  description: string | null;
  verification_finished_at: string | null;
  filters: { filter_id: number; name: string; value: string | number | boolean }[];
  images: { url: string; position: number }[];
}

interface Stats {
  users: Record<UserState, number>;
  banned_users: number;
  open_reports: number;
  listings: Record<ListingStatus, number>;
}
```

Etykiety stanów kont: `uncreated_account` „Bez profilu”, `unverified` „Czeka na weryfikację”, `verified` „Zweryfikowany”, `admin` „Administrator”.
Etykiety statusów ogłoszeń: `pending` „Oczekuje”, `processing` „Sprawdza AI”, `accepted` „Aktywne”, `rejected` „Odrzucone”.

## 5. Endpointy

| Metoda i ścieżka | Parametry / body | Odpowiedź |
|---|---|---|
| `GET /api/admin/stats` | | `Stats` |
| `GET /api/admin/users` | query: `q` (maks. 100 znaków; mail, nick, imię, nazwisko), `state`, `banned` (`true`/`false`), `limit`, `offset` | `Page<User>`, od najnowszych |
| `POST /api/admin/users` | patrz niżej | 201 `UserDetails` |
| `GET /api/admin/users/{id}` | | `UserDetails` |
| `PUT /api/admin/users/{id}/state` | `{"state": AssignableState}` | `UserDetails` |
| `PUT /api/admin/users/{id}/ban` | | 204, wylogowuje wszystkie urządzenia |
| `DELETE /api/admin/users/{id}/ban` | | 204, zdejmuje bana |
| `DELETE /api/admin/users/{id}/sessions` | | 204, wylogowuje wszystkie urządzenia |
| `GET /api/admin/listings` | query: `status` (jeden), `user_id`, `q` (maks. 100 znaków; nazwa i opis), `sort` (`newest`/`oldest`), `limit`, `offset` | `Page<ListingItem>` |
| `GET /api/admin/listings/{id}` | | `ListingDetails` |
| `PUT /api/admin/listings/{id}/verdict` | patrz niżej | `ListingDetails` |
| `DELETE /api/admin/listings/{id}` | | 204, nieodwracalne, razem ze zdjęciami |
| `GET /api/user/class` | | `{id: number, name: string}[]` |

Parametrów bez wartości nie wysyłaj wcale (`?state=` daje 422).

### Tworzenie użytkownika

```json
{ "email": "jan@example.com", "username": "jan.nowak", "first_name": "Jan", "last_name": "Nowak", "class_id": 1, "state": "verified" }
```

- `username`: 3–50 znaków, tylko `A–Z a–z 0–9 _ . -`. `first_name` i `last_name`: 1–100 znaków.
- `class_id` jest opcjonalne (np. nauczyciel). `state` jest opcjonalne, domyślnie `verified`.
- Nie ma pola hasła. Nowe konto ma `is_active: false`, a użytkownik dostaje maila z instrukcją ustawienia hasła. Napisz to w formularzu i w komunikacie po utworzeniu.
- Błędy: 409 `EMAIL_TAKEN`, 409 `USERNAME_TAKEN`, 422 `CLASS_NOT_FOUND`. Pokaż je przy odpowiednim polu.

### Decyzja o ogłoszeniu

```json
{ "status": "rejected", "note": "Zdjęcie nie przedstawia przedmiotu", "updated_at": "2026-12-22T15:22:55.436000" }
```

- Działa w **każdym** statusie, więc można też odrzucić aktywne ogłoszenie albo przywrócić odrzucone.
- `note`: maks. 500 znaków, **wymagane przy `rejected`**, opcjonalne przy `accepted`. Autor na razie go nie widzi, to notatka dla administracji.
- `updated_at`: przepisz **dokładnie ten sam tekst** z obejrzanych szczegółów. Nie przepuszczaj go przez `Date`, bo straci format, i nie pobieraj świeżej wartości tuż przed wysłaniem, bo zabezpieczenie przestanie działać.
- 409 `LISTING_CHANGED`: ogłoszenie zmieniło się od otwarcia (edycja autora albo praca AI). Pobierz je ponownie, pokaż komunikat i pozwól zdecydować jeszcze raz. Nie ponawiaj automatycznie i zachowaj wpisaną notatkę.

### Pozostałe błędy

- 404 `USER_NOT_FOUND`, 404 `LISTING_NOT_FOUND`: ekran „Nie znaleziono” z powrotem do listy.
- 409 `PROFILE_NOT_CREATED`: stanu konta bez profilu nie da się zmienić. Dla `username === null` wyłącz te akcje i wyjaśnij dlaczego.
- 409 `CANNOT_MODIFY_SELF`: admin nie może zbanować siebie ani zmienić własnego stanu. Na własnym koncie (porównaj z `id` z `/api/user/me`) wyłącz te akcje.

## 6. Ekrany

1. **Logowanie** (`/login`).
2. **Pulpit** (`/`): liczniki ze `stats`. Najbardziej widoczne to, co wymaga reakcji: konta czekające na weryfikację i oczekujące ogłoszenia. Każdy licznik prowadzi do listy z odpowiednim filtrem.
3. **Użytkownicy** (`/users`): tabela z wyszukiwarką (debounce ok. 300 ms), filtrem stanu i bana, przyciskiem „Dodaj użytkownika”. Przy kontach `unverified` szybka akcja „Zweryfikuj”.
4. **Użytkownik** (`/users/:id`): dane, powiązane konta, liczba aktywnych sesji i ogłoszeń z linkiem do `/listings?user_id=…`. Akcje: zweryfikuj, cofnij weryfikację, nadaj lub odbierz rolę administratora, zbanuj, odbanuj, wyloguj ze wszystkich urządzeń.
5. **Ogłoszenia** (`/listings`): lista z miniaturą, ceną, kategorią, autorem i datą. Zakładki: Wszystkie, Oczekujące, Sprawdza AI, Aktywne, Odrzucone. Zakładka „Oczekujące” domyślnie sortuje od najstarszych.
6. **Ogłoszenie** (`/listings/:id`): galeria z powiększeniem, opis, filtry, autor z linkiem do profilu, historia weryfikacji (status, notatka, liczba prób, data). Akcje: zaakceptuj, odrzuć z powodem (kilka gotowych powodów do kliknięcia i własny tekst), usuń.

### Zachowanie

- Zbanowanie, nadanie i odebranie roli administratora, wylogowanie wszystkich urządzeń oraz usunięcie ogłoszenia wymagają potwierdzenia, które nazywa osobę lub ogłoszenie i skutek.
- Po udanej akcji pokaż powiadomienie i odśwież dane, których dotyczyła (szczegóły, listy, statystyki). Bez optymistycznych aktualizacji: pokazuj stan potwierdzony przez serwer.
- W trakcie żądania blokuj przycisk, żeby nie wysłać go dwa razy.
- Każdy widok ma stan ładowania, pusty i błędu z przyciskiem „Spróbuj ponownie”.
- Szczegółów ogłoszenia nie podmieniaj po cichu w tle (`refetchOnWindowFocus: false`), żeby admin nie zatwierdził treści, której nie zauważył.
- Backend sam sprawdza ogłoszenia przez AI, więc `pending` może po kilku sekundach zmienić status. Ogłoszenie `pending` z `verification_attempts >= 3` oznacz „Wymaga ręcznej decyzji”, bo AI już go nie sprawdzi.
- Edycja ogłoszenia przez autora zaczyna weryfikację od nowa, także po odrzuceniu przez admina.
- Przy odrzuceniu przez AI `verification_note` to notatka dla administratora: która zasada i co na to wskazuje. Autor jej nie widzi. Ogłoszenie w `pending` z trzema próbami czeka na decyzję człowieka.
- Użytkownik może sam usunąć konto, także w trakcie przeglądania: znikają wtedy też jego ogłoszenia i zgłoszenia na niego, więc 404 pokaż jako „Już nie istnieje” i odśwież listę. Administrator nie usunie swojego konta, dopóki inny nie odbierze mu roli.

## 6a. Zgłoszenia

```ts
type ReportStatus = "open" | "resolved" | "dismissed";
type ReportTarget = "user" | "listing" | "conversation";
type ReportReason = "spam" | "scam" | "harassment" | "inappropriate" | "other";
interface ReportPerson { id: string; email: string; username: string | null; is_banned: boolean }

interface Report {
  id: string;
  target_type: ReportTarget;
  reason: ReportReason;
  description: string | null;
  status: ReportStatus;
  admin_note: string | null;      // widoczna tylko dla administracji
  created_at: string;
  handled_at: string | null;
  handled_by: { id: string; email: string } | null;
  reporter: ReportPerson;
  reported_user: ReportPerson;    // osoba, autor ogłoszenia albo rozmówca
  listing: { id: string | null; name: string } | null;  // id null = ogłoszenie usunięto
  has_messages: boolean;          // true = można obejrzeć zgłoszoną rozmowę
}

// `image.url` to ścieżka w API: pobieraj z nagłówkiem Authorization. `body` jest puste przy zdjęciu bez podpisu.
interface ReportMessage { id: number; body: string; image: { url: string; width: number; height: number } | null; created_at: string; sender: { id: string; username: string | null } }
```

| Metoda i ścieżka | Parametry / body | Odpowiedź |
|---|---|---|
| `GET /api/admin/reports` | query: `status`, `target_type`, `user_id` (zgłoszona osoba), `sort` (`newest`/`oldest`), `limit`, `offset` | `Page<Report>` |
| `GET /api/admin/reports/{id}` | | `Report` |
| `GET /api/admin/reports/{id}/messages` | query: `limit` (domyślnie 50), `before` (id: starsze wiadomości) | `{items: ReportMessage[], has_more: boolean}`, od najstarszej |
| `GET /api/admin/reports/{id}/messages/{message_id}/image` | | plik WebP |
| `PUT /api/admin/reports/{id}/status` | `{"status": ReportStatus, "note"?: string}`; `note` do 1000 znaków, pominięte **czyści** notatkę | `Report` |

Etykiety: `open` „Otwarte”, `resolved` „Rozwiązane”, `dismissed` „Odrzucone”; `spam` „Spam”, `scam` „Oszustwo”, `harassment` „Nękanie”, `inappropriate` „Nieodpowiednie treści”, `other` „Inne”; `user` „Osoba”, `listing` „Ogłoszenie”, `conversation` „Rozmowa”.

- **Pulpit:** licznik `open_reports` wśród spraw wymagających reakcji.
- **Lista** (`/reports`): domyślnie otwarte, od najstarszych.
- **Szczegóły** (`/reports/:id`): kto, kogo, za co, opis. Linki do obu osób i do ogłoszenia (gdy `id` nie jest `null`). Przy `has_messages` podgląd rozmowy, z wyróżnionymi wiadomościami zgłoszonej osoby. Widać tylko wiadomości wysłane do chwili zgłoszenia: napisz to przy podglądzie.
- Zmiana statusu **sama niczego nie robi** ze zgłoszoną osobą ani ogłoszeniem. Umieść obok akcje „Zbanuj” i „Odrzuć/Usuń ogłoszenie” z istniejących endpointów, a status zmieniaj osobno.
- Na ekranie użytkownika dodaj link do zgłoszeń na niego (`/reports?user_id=…`).
- Błędy: 404 `REPORT_NOT_FOUND`, 409 `NOT_A_CONVERSATION`.

## 6b. Kategorie i filtry

```ts
type FilterDefinition =
  | { type: "select"; options: string[] }                             // 1–200 różnych opcji, każda 1–100 znaków
  | { type: "range"; unit?: string; min?: number; max?: number }      // unit do 20 znaków, min <= max
  | { type: "boolean" };

interface Category {
  id: number;
  name: string;
  parent_id: number | null;         // null = kategoria główna
  listing_count: number;            // tylko bezpośrednio w tej kategorii
  filter_ids: number[];             // własne: te można edytować
  inherited_filter_ids: number[];   // po kategoriach nadrzędnych: tylko do odczytu
  selectable: boolean;              // true = brak podkategorii, można tu dodawać ogłoszenia
}

interface Filter {
  id: number;
  name: string;
  definition: FilterDefinition;
  category_ids: number[];           // gdzie przypięty bezpośrednio
  listing_count: number;
}
```

| Metoda i ścieżka | Body | Odpowiedź |
|---|---|---|
| `GET /api/admin/categories` | | `Category[]`, płaska lista; drzewo zbuduj po `parent_id` |
| `POST /api/admin/categories` | `{"name", "parent_id"?, "filter_ids"?}` | 201 `Category` |
| `PATCH /api/admin/categories/{id}` | `{"name"}` | `Category` |
| `PUT /api/admin/categories/{id}/filters` | `{"filter_ids": number[]}`, zastępuje całą listę własnych filtrów | `Category` |
| `DELETE /api/admin/categories/{id}` | | 204 |
| `GET /api/admin/filters` | | `Filter[]` |
| `POST /api/admin/filters` | `{"name", "definition"}` | 201 `Filter` |
| `PATCH /api/admin/filters/{id}` | `{"name"?, "definition"?}`; `definition` podawaj w całości | `Filter` |
| `DELETE /api/admin/filters/{id}` | | 204 |

Nazwy: 1–100 znaków.

**Potwierdzanie utraty danych.** `PUT …/filters`, `PATCH` i `DELETE` filtra mogą zwrócić 409 `FILTER_IN_USE` z polem `detail.listing_count`. Nic się wtedy nie zmieniło. Pokaż ostrzeżenie, ile ogłoszeń straci wartość filtra, i dopiero po potwierdzeniu powtórz to samo żądanie z `?force=true`. Nigdy nie wysyłaj `force=true` od razu. Zmiana nazwy opcji w `select` to dla API usunięcie starej i dodanie nowej, więc też o to zapyta.

| Status | `code` | Znaczenie |
|---|---|---|
| 409 | `CATEGORY_EXISTS`, `FILTER_EXISTS` | Nazwa zajęta; pokaż przy polu |
| 409 | `CATEGORY_HAS_LISTINGS` | Nie można usunąć kategorii z ogłoszeniami ani dodać do niej podkategorii (`detail.listing_count`) |
| 409 | `CATEGORY_HAS_CHILDREN` | Najpierw usuń podkategorie |
| 404 | `CATEGORY_NOT_FOUND`, `FILTER_NOT_FOUND` | Ktoś już to usunął; odśwież listę. `CATEGORY_NOT_FOUND` przy tworzeniu dotyczy `parent_id` |
| 422 | `FILTER_NOT_FOUND` | Nieistniejący filtr w `filter_ids` (`detail.filter_id`) |

- **Kategorie** (`/categories`): rozwijane drzewo z liczbą ogłoszeń. Dodawanie głównej i podkategorii, zmiana nazwy, usuwanie, wybór filtrów. Odziedziczone filtry pokaż jako zaznaczone i zablokowane. Akcje, które API odrzuci (np. usunięcie przy `listing_count > 0`), wyłącz z wyjaśnieniem.
- **Filtry** (`/filters`): lista z typem, kategoriami i liczbą ogłoszeń. Formularz zależny od typu, dla `select` z dodawaniem, usuwaniem i zmianą kolejności opcji.
- Po każdej zmianie odśwież i kategorie, i filtry. Dodaj testy: `FILTER_IN_USE` → potwierdzenie → powtórzenie z `force=true` oraz anulowanie, które niczego nie wysyła.

## 7. Czego nie ma w API

Nie buduj ekranów ani atrap dla: edycji danych użytkownika, usuwania kont, edycji treści ogłoszeń, zarządzania klasami, przenoszenia kategorii do innej nadrzędnej, zmiany kolejności kategorii, dziennika działań, powodu i czasu trwania bana, przeglądania rozmów, których nikt nie zgłosił.

## 8. Testy i odbiór

Napisz testy (Vitest + Testing Library + MSW) co najmniej dla:

- kilku równoczesnych odpowiedzi 401, które dają tylko **jedno** odświeżenie, a potem ponowienie wszystkich żądań,
- nieudanego odświeżenia, które kończy się wylogowaniem,
- 401 przy logowaniu, które nie uruchamia odświeżania,
- odrzucenia bez powodu, które nie wysyła żądania,
- niezmienionego `updated_at` w decyzji oraz obsługi `LISTING_CHANGED` z zachowaną notatką,
- wszystkich trzech postaci błędu `detail`,
- wyłączonych akcji na własnym koncie i na koncie bez profilu.

Praca jest skończona, gdy sprawdzanie typów, testy i build produkcyjny przechodzą bez błędów, a README opisuje uruchomienie, `BACKEND_URL` i wdrożenie. Na końcu wypisz krótko, co zostało zrobione, czego nie udało się sprawdzić i czego brakuje w API.
