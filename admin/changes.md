# Zmiany w panelu administracyjnym (2026-12-22)

Co dołożyć do panelu zbudowanego według pierwszej wersji `prompt.md`. Ten plik wystarczy: zawiera wszystkie nowe typy i endpointy. Kto zaczyna od zera, bierze aktualny `prompt.md` i pomija ten plik.

**Dotychczasowe endpointy działają bez zmian**, więc obecne ekrany się nie zepsują. Logowanie, tokeny, format błędów, listy (`items` + `next_offset`) i daty (UTC bez `Z`) są takie jak dotąd. Użyj istniejącego klienta API, komponentów i stylów.

## Lista zmian

**Istniejące ekrany**
- [ ] Typ `Stats`: nowe pole `open_reports: number`
- [ ] Pulpit: licznik otwartych zgłoszeń, prowadzi do `/reports?status=open`
- [ ] Menu: „Zgłoszenia” (z liczbą otwartych), „Kategorie”, „Filtry”
- [ ] Ekran użytkownika: link „Zgłoszenia na tę osobę” do `/reports?user_id=…`

**Nowe ekrany**
- [ ] `/reports`: lista zgłoszeń z filtrami
- [ ] `/reports/:id`: szczegóły, podgląd zgłoszonej rozmowy, notatka i zmiana statusu
- [ ] `/categories`: drzewo kategorii, dodawanie, zmiana nazwy, usuwanie, wybór filtrów
- [ ] `/filters`: lista filtrów, dodawanie, edycja, usuwanie

**Wspólne**
- [ ] Obsługa 409 `FILTER_IN_USE`: ostrzeżenie, potwierdzenie, powtórzenie z `?force=true`
- [ ] Polskie komunikaty dla nowych kodów błędów
- [ ] Testy nowych ekranów

Proponowana kolejność: pulpit i menu, zgłoszenia, filtry, kategorie (korzystają z listy filtrów).

## 1. Statystyki (zmienione)

`GET /api/admin/stats` zwraca dodatkowo `open_reports`:

```json
{
  "users": { "uncreated_account": 0, "unverified": 3, "verified": 120, "admin": 2 },
  "banned_users": 1,
  "open_reports": 4,
  "listings": { "pending": 2, "processing": 0, "accepted": 85, "rejected": 6 }
}
```

Odśwież statystyki po zmianie statusu zgłoszenia.

## 2. Zgłoszenia (nowe)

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

interface ReportMessage { id: number; body: string; created_at: string; sender: { id: string; username: string | null } }
```

| Metoda i ścieżka | Parametry / body | Odpowiedź |
|---|---|---|
| `GET /api/admin/reports` | query: `status`, `target_type`, `user_id` (zgłoszona osoba), `sort` (`newest`/`oldest`), `limit`, `offset` | `Page<Report>` |
| `GET /api/admin/reports/{id}` | | `Report` |
| `GET /api/admin/reports/{id}/messages` | query: `limit` (domyślnie 50), `before` (id: starsze wiadomości) | `{items: ReportMessage[], has_more: boolean}`, od najstarszej |
| `PUT /api/admin/reports/{id}/status` | `{"status": ReportStatus, "note"?: string}`; `note` do 1000 znaków, pominięte **czyści** notatkę | `Report` |

Etykiety: `open` „Otwarte”, `resolved` „Rozwiązane”, `dismissed` „Odrzucone”; `spam` „Spam”, `scam` „Oszustwo”, `harassment` „Nękanie”, `inappropriate` „Nieodpowiednie treści”, `other` „Inne”; `user` „Osoba”, `listing` „Ogłoszenie”, `conversation` „Rozmowa”.

- **Pulpit:** licznik `open_reports` wśród spraw wymagających reakcji.
- **Lista** (`/reports`): domyślnie otwarte, od najstarszych.
- **Szczegóły** (`/reports/:id`): kto, kogo, za co, opis. Linki do obu osób i do ogłoszenia (gdy `id` nie jest `null`). Przy `has_messages` podgląd rozmowy, z wyróżnionymi wiadomościami zgłoszonej osoby. Widać tylko wiadomości wysłane do chwili zgłoszenia: napisz to przy podglądzie.
- Zmiana statusu **sama niczego nie robi** ze zgłoszoną osobą ani ogłoszeniem. Umieść obok akcje „Zbanuj” i „Odrzuć/Usuń ogłoszenie” z istniejących endpointów, a status zmieniaj osobno.
- Na ekranie użytkownika dodaj link do zgłoszeń na niego (`/reports?user_id=…`).
- Błędy: 404 `REPORT_NOT_FOUND`, 409 `NOT_A_CONVERSATION`.

## 3. Kategorie i filtry (nowe)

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

## 4. Jak sprawdzić

1. Z aplikacji mobilnej albo przez `http://localhost:8000/docs` wyślij `POST /api/report` jako zwykły użytkownik. Zgłoszenie pojawia się na liście, a licznik rośnie.
2. Zgłoś rozmowę, potem napisz w niej jeszcze jedną wiadomość. W panelu nowej wiadomości **nie** widać.
3. Rozwiąż zgłoszenie z notatką, a potem otwórz je ponownie.
4. Dodaj filtr, kategorię główną z tym filtrem i podkategorię. W podkategorii filtr jest odziedziczony i zablokowany.
5. Dodaj w podkategorii ogłoszenie z tym filtrem i spróbuj filtr usunąć. Pojawia się ostrzeżenie z liczbą ogłoszeń, a anulowanie niczego nie zmienia.
6. Spróbuj usunąć kategorię z ogłoszeniem. Akcja jest wyłączona albo pokazuje czytelny powód.

## Czego nadal nie ma w API

Przenoszenia i zmiany kolejności kategorii, zarządzania klasami, edycji danych użytkownika, usuwania kont, dziennika działań, powodu i czasu trwania bana, przeglądania niezgłoszonych rozmów. Nie rób dla nich atrap.
