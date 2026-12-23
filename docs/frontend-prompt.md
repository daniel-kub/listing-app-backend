# Zadanie: profil autora, czat, blokowanie, zgłaszanie i usuwanie konta

Rozbuduj istniejącą aplikację mobilną (React Native) z ogłoszeniami szkolnymi. Backend jest gotowy i **nie wolno go zmieniać**. Nie wymyślaj endpointów ani pól; jeśli czegoś brakuje, wypisz to na końcu.

## Jak pracować

1. Najpierw przejrzyj projekt: klient API, odświeżanie tokenu, nawigację, kartę ogłoszenia, style, pobieranie danych. Używaj tego, co jest, i nie dodawaj bibliotek bez potrzeby.
2. **Rób po jednym etapie.** Po każdym uruchom sprawdzanie typów, linter i testy projektu, krótko napisz, co działa, i dopiero wtedy przejdź dalej.
3. Teksty w interfejsie po polsku. Każdy ekran ma stan ładowania, pusty i błędu z przyciskiem „Spróbuj ponownie”.

| Etap | Co powstaje |
|---|---|
| 1 | Kategorie i filtry pobierane z API |
| 2 | Profil autora i jego ogłoszenia |
| 3 | Czat: kroki A i B (bez WebSocketa), potem C (na żywo) |
| 4 | Blokowanie i zgłaszanie (krok D) |
| 5 | Usuwanie konta |

## Zasady wspólne dla API

- Każde żądanie ma nagłówek `Authorization: Bearer <access_token>`.
- Błąd w `detail` ma jedną z trzech postaci: tekst, obiekt `{"code", "message"}` albo lista (walidacja, 422). Logikę opieraj na `code`, użytkownikowi pokazuj `message`.
- Daty są w UTC **bez** `Z` na końcu: dodaj `Z` przed parsowaniem.
- Ścieżki `/media/...` są względne: dodaj na początku adres backendu. Nie wymagają tokenu.
- Odpowiedź 204 nie ma body, więc nie parsuj jej jako JSON.
- `username`, `class_name`, `avatar_url` i `main_image` mogą być `null`. Bez nicku pokaż „Użytkownik”, bez zdjęcia inicjał albo ikonę, bez klasy ukryj to pole.

## Etap 1: kategorie i filtry

Administrator może teraz w każdej chwili dodać, zmienić albo usunąć kategorie i filtry. Sprawdź, czy aplikacja nie ma ich wpisanych na stałe, i popraw to.

`GET /api/listing/categories` zwraca drzewo:

```ts
interface CategoryNode {
  id: number;
  name: string;
  children: CategoryNode[];     // dowolna głębokość
  selectable: boolean;          // true = tu można dodać ogłoszenie
  filters: { id: number; name: string; definition: FilterDefinition }[]; // razem z odziedziczonymi
}
type FilterDefinition =
  | { type: "select"; options: string[] }
  | { type: "range"; unit?: string; min?: number; max?: number }
  | { type: "boolean" };
```

- Formularz ogłoszenia i wyszukiwarkę buduj z `definition`, bez warunków na konkretne `id` lub nazwy.
- `unit`, `min` i `max` mogą nie istnieć. Nieznany `type` pomiń zamiast wywracać ekran.
- W szczegółach ogłoszenia pomiń filtr, którego `filter_id` nie ma w drzewie.
- Nie trzymaj drzewa w cache na stałe. Po 422 z kodem `CATEGORY_NOT_FOUND`, `CATEGORY_NOT_LEAF`, `FILTER_NOT_ALLOWED`, `FILTER_NOT_FOUND` albo `INVALID_FILTER_VALUE` pobierz je ponownie, pokaż `message` i zachowaj resztę formularza.

## Etap 2: profil autora

**Autor w ogłoszeniu.** `GET /api/listing` (każdy element `items`), `GET /api/listing/{id}` i odpowiedź `PATCH` mają pole:

```json
"author": { "id": "6f1c…", "username": "jan.nowak", "avatar_url": "/media/avatars/3f2a….webp" }
```

Odpowiedź `POST /api/listing` go **nie** ma.

**Profil.** `GET /api/user/{user_id}`:

```json
{ "id": "6f1c…", "created_at": "2026-11-02T09:15:00.000000", "username": "jan.nowak", "class_name": "1A", "avatar_url": null, "is_blocked": false }
```

404 oznacza, że konto nie istnieje albo jest zbanowane. Imienia, nazwiska ani maila API nie zwraca, więc nie rób na nie miejsca.

**Ogłoszenia osoby.** `GET /api/listing?user_id={id}&limit=20&offset=0` → `{items, next_offset}`; `next_offset: null` to koniec. Działa razem z dotychczasowymi parametrami wyszukiwania. Cudze ogłoszenia są tylko zaakceptowane. Nieznana osoba daje pustą listę, a nie 404.

Do zrobienia:

- W szczegółach ogłoszenia klikalny blok autora (zdjęcie, nick, strzałka). Przy `is_mine` prowadzi do „Moich ogłoszeń” albo własnego profilu.
- Ekran profilu: zdjęcie, nick, klasa, „W aplikacji od: listopad 2026”, pod spodem ogłoszenia na istniejącej karcie. Jedna `FlatList` z nagłówkiem, bez zagnieżdżania w `ScrollView`, z doładowywaniem i odświeżaniem.
- Klucz cache listy zawiera `user_id`. Duplikaty usuwaj po `id`, bo nowe ogłoszenie przesuwa strony.
- Polubienie na profilu widać też na głównej liście i odwrotnie.
- Własnych ogłoszeń nie można polubić (409 `OWN_LISTING`): przy `is_mine: true` ukryj serduszko wszędzie, na kartach i w szczegółach.

## Etapy 3 i 4: czat, blokowanie i zgłaszanie

WebSocket jest wbudowany w React Native, nie dodawaj do niego biblioteki (backend nie używa Socket.IO).

### Jedna zasada, która wszystko upraszcza

**Wysyłasz i pobierasz przez zwykłe REST. WebSocket tylko odbiera** informacje, że coś się zmieniło. Gdy gniazdo padnie, nic nie ginie: po powrocie dociągasz brakujące wiadomości przez REST.

### REST

Nagłówek `Authorization: Bearer <access_token>` jak wszędzie.

| Żądanie | Opis |
|---|---|
| `POST /api/chat` | Pierwsza wiadomość do autora: `{"listing_id", "body", "client_id"}` → 201 `Message`. Jeśli rozmowa już istnieje, dopisuje do niej |
| `GET /api/chat?limit=20&offset=0` | Lista rozmów, ostatnio aktywne na górze → `{items: Conversation[], next_offset: number \| null}` |
| `GET /api/chat?listing_id=…` | To samo dla jednego ogłoszenia; kupujący dostaje najwyżej jedną rozmowę |
| `GET /api/chat/unread` | `{"unread_count": 3}`: wszystkie nieprzeczytane wiadomości, na ikonę zakładki |
| `GET /api/chat/{id}` | Jedna `Conversation` |
| `GET /api/chat/{id}/messages?limit=50` | Najnowsze wiadomości → `{items: Message[], has_more: boolean}` |
| `…/messages?before={id}` | Starsze niż `id` (przewijanie w górę) |
| `…/messages?after={id}` | Nowsze niż `id` (po ponownym połączeniu); przy `has_more: true` pobieraj dalej |
| `POST /api/chat/{id}/messages` | `{"body", "client_id"}` → 201 `Message` |
| `PUT /api/chat/{id}/read` | `{"message_id"}`: przeczytane do tej wiadomości włącznie → 204 bez body |

`items` z wiadomościami są **zawsze od najstarszej do najnowszej**.

```ts
interface Message {
  id: number;                 // rośnie; po nim sortuj
  conversation_id: string;
  client_id: string | null;
  body: string;               // 1–2000 znaków, zwykły tekst
  is_mine: boolean;
  created_at: string;         // UTC bez "Z": dodaj "Z" przed parsowaniem
}

interface Conversation {
  id: string;
  created_at: string;
  role: "buyer" | "seller";   // moja rola
  can_send: boolean;          // false = nie można pisać, zablokuj pole tekstowe
  blocked_by_me: boolean;     // true = pokaż „Zablokowano tę osobę” i przycisk „Odblokuj”
  listing: {
    id: string | null;        // null, gdy is_available = false
    name: string;
    price: number | null;
    main_image: string | null; // ścieżka względna: dodaj adres backendu
    is_available: boolean;
  };
  other_user: { id: string; username: string | null; avatar_url: string | null };
  unread_count: number;
  my_last_read_id: number;
  other_last_read_id: number; // moja wiadomość jest przeczytana, gdy id <= other_last_read_id
  last_message: Message;
}
```

Błędy mają postać `{"detail": {"code", "message"}}`; pokaż `message`:

| Status | `code` |
|---|---|
| 404 | `CONVERSATION_NOT_FOUND`, `LISTING_NOT_FOUND` |
| 409 | `OWN_LISTING`: własne ogłoszenie, `USER_BLOCKED`: to Ty zablokowałeś tę osobę, `RECIPIENT_UNAVAILABLE`: rozmówca niedostępny |
| 429 | `TOO_MANY_MESSAGES`: limit 30 wiadomości na minutę i 20 nowych rozmów na godzinę, nagłówek `Retry-After` w sekundach |
| 422 | Pusta albo za długa wiadomość (`detail` jest wtedy listą) |

### WebSocket: `/api/chat/ws`

Adres to adres backendu z `http` zamienionym na `ws` (a `https` na `wss`). **Token wysyłasz w pierwszej ramce, nie w adresie ani nagłówku:**

```
→ {"type":"auth","token":"<access_token>"}      w ciągu 10 sekund od połączenia
← {"type":"ready"}
← {"type":"message","message":{ …Message }}
← {"type":"read","conversation_id":"…","by_me":false,"last_read_id":271}
→ {"type":"ping"}                               dokładnie taki tekst, bez spacji
← {"type":"pong"}
```

- `message` przychodzi na wszystkie urządzenia obu osób, także na to, z którego wysłano. Dlatego usuwaj duplikaty.
- `read` z `by_me: false`: rozmówca przeczytał, ustaw `other_last_read_id`. Z `by_me: true`: przeczytano na innym Twoim urządzeniu, ustaw `my_last_read_id`.
- Nieznane typy ignoruj.
- Połączenie działa dalej po wygaśnięciu access tokenu, nie trzeba go wtedy odnawiać.

| Kod zamknięcia | Co zrobić |
|---|---|
| 4401 | Odśwież token **istniejącą funkcją** (jedno odświeżenie naraz!) i połącz się ponownie; gdy odświeżenie da 401, wyloguj |
| 4403 | Konto niezweryfikowane: nie łącz się ponownie |
| 4429 i każdy inny | Połącz się ponownie z opóźnieniem |

### Kolejność prac nad czatem

#### Krok A: Lista i ekran rozmowy (tylko REST)

- Zakładka „Wiadomości”: zdjęcie i nick rozmówcy, nazwa ogłoszenia, ostatnia wiadomość (własna z „Ty: ”), czas, liczba nieprzeczytanych.
- Ekran rozmowy: `FlatList` z `inverted` (odwróć kolejność danych), starsze wiadomości przez `before`, pole tekstowe nad klawiaturą, na górze pasek ogłoszenia. Przy `is_available: false` pasek jest nieklikalny z dopiskiem „Ogłoszenie niedostępne”.
- Po wejściu i po każdej nowej wiadomości na otwartym ekranie wywołaj `PUT …/read` z najwyższym `id`.
- Stany: ładowanie, pusta lista, błąd z „Spróbuj ponownie”.

#### Krok B: Wysyłanie i „Napisz” przy ogłoszeniu

- Dla każdej wiadomości utwórz raz UUID `client_id`. Pokaż ją od razu jako „Wysyłanie…”, a po odpowiedzi podmień na wersję z serwera.
- Przy błędzie sieci pokaż „Nie wysłano. Ponów”. Ponowienie używa **tego samego** `client_id`: backend nie utworzy duplikatu.
- Na ogłoszeniu przycisk „Napisz” (ukryty przy `is_mine`): sprawdź `GET /api/chat?listing_id=…`. Jest rozmowa: otwórz ją. Nie ma: otwórz pusty ekran, a rozmowę utworzy pierwsza wiadomość przez `POST /api/chat`; `conversation_id` weź z odpowiedzi.

#### Krok C: WebSocket

Jedno połączenie na całą aplikację, w jednym module poza ekranami:

```ts
export function mergeMessages(current: Message[], incoming: Message[]): Message[] {
  const byId = new Map(current.map((m) => [m.id, m]));
  for (const m of incoming) byId.set(m.id, m);
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

class ChatSocket {
  private ws: WebSocket | null = null;
  private retry = 0;
  private timer?: ReturnType<typeof setTimeout>;
  private enabled = false;

  constructor(private deps: {
    url: string;
    getToken: () => string | null;
    refreshToken: () => Promise<boolean>; // istniejąca funkcja; false = sesja wygasła
    onReady: () => void;                  // dociągnij brakujące dane przez REST
    onEvent: (event: any) => void;
  }) {}

  start() { if (!this.enabled) { this.enabled = true; this.retry = 0; this.connect(); } }

  stop() {
    this.enabled = false;
    clearTimeout(this.timer);
    this.ws?.close();
    this.ws = null;
  }

  private connect() {
    const token = this.deps.getToken();
    if (!this.enabled || !token) return;
    const ws = new WebSocket(this.deps.url);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
    ws.onmessage = ({ data }) => {
      if (this.ws !== ws) return;
      const event = JSON.parse(data);
      if (event.type === "ready") { this.retry = 0; this.deps.onReady(); }
      else this.deps.onEvent(event);
    };
    ws.onclose = async ({ code }) => {
      if (this.ws !== ws || !this.enabled) return; // stare albo celowo zamknięte
      this.ws = null;
      if (code === 4403) return;
      if (code === 4401) {
        const ok = await this.deps.refreshToken().catch(() => true); // błąd sieci: próbuj dalej
        if (!ok || !this.enabled) return;
      }
      const delay = Math.min(30_000, 1000 * 2 ** this.retry++) + Math.random() * 1000;
      this.timer = setTimeout(() => this.connect(), delay);
    };
  }
}
```

Podłączenie:

- `start()` po zalogowaniu i po powrocie aplikacji na pierwszy plan, `stop()` po wylogowaniu i przejściu w tło (`AppState`).
- `onReady`: odśwież listę rozmów i licznik, a w otwartej rozmowie pobierz `?after={najwyższe znane id}`.
- `message`: dodaj do rozmowy przez `mergeMessages` i usuń lokalną „Wysyłanie…” z tym samym `client_id`; zaktualizuj listę rozmów i licznik. To samo zrób z odpowiedzią `POST`, bo nie wiadomo, co przyjdzie pierwsze.
- Nieznane `conversation_id`: pobierz `GET /api/chat/{id}`.

#### Krok D: Blokowanie i zgłaszanie

| Żądanie | Opis |
|---|---|
| `PUT /api/user/{id}/block`, `DELETE /api/user/{id}/block` | Zablokuj / odblokuj → 204, można powtarzać |
| `GET /api/user/blocked` | `[{id, username, avatar_url, blocked_at}]` na ekran „Zablokowani” w ustawieniach |
| `POST /api/report` | 201 `{"id", "message"}`; pokaż `message` |

```json
{ "conversation_id": "…", "reason": "harassment", "description": "opcjonalny opis, do 1000 znaków" }
```

- Podaj **dokładnie jedno** z: `user_id` (z profilu), `listing_id` (z ogłoszenia), `conversation_id` (z rozmowy).
- `reason`: `spam` „Spam”, `scam` „Oszustwo”, `harassment` „Nękanie”, `inappropriate` „Nieodpowiednie treści”, `other` „Inne” (wtedy `description` jest wymagany).
- Błędy: 409 `ALREADY_REPORTED` i `CANNOT_REPORT_SELF`, 404 gdy tego już nie ma, 429 `TOO_MANY_REPORTS`.
- Menu „⋯” z „Zgłoś” i „Zablokuj” dodaj w rozmowie i na profilu, a samo „Zgłoś” na cudzym ogłoszeniu. Blokada wymaga potwierdzenia. Po zgłoszeniu rozmowy lub osoby zaproponuj też blokadę.
- Przed zgłoszeniem rozmowy napisz: „Administracja zobaczy wiadomości z tej rozmowy wysłane do tej pory”.
- Blokada działa w obie strony, ale dotyczy tylko czatu. `GET /api/user/{id}` zwraca `is_blocked` (czy ja zablokowałem).
- Gdy `can_send` to `false`, a `blocked_by_me` też `false`, napisz tylko „Nie możesz teraz pisać do tej osoby”. Nie sugeruj, że to blokada.
- Po zablokowaniu lub odblokowaniu odśwież rozmowę, bo nie ma o tym zdarzenia w WebSockecie.

## Etap 5: usuwanie konta

Przycisk „Usuń konto” w ustawieniach, dostępny w każdym stanie konta.

| Żądanie | Opis |
|---|---|
| `POST /api/auth/delete-account` | Bez body; wysyła 6-cyfrowy kod na mail konta → 200 `{"message"}` |
| `POST /api/auth/delete-account/confirm` | `{"code": "123456"}` → 204, konto nie istnieje |

- Najpierw ekran z ostrzeżeniem: znikną profil, ogłoszenia, zdjęcia i rozmowy (także u rozmówców) i nie da się tego cofnąć. Dopiero po potwierdzeniu wyślij kod.
- Błędy: 400 `INVALID_CODE`, 409 `ADMIN_ACCOUNT`, 429 `TOO_MANY_CODES` (nagłówek `Retry-After`; wcześniejszy kod mógł już dojść, więc pozwól go wpisać).
- Po 204 zatrzymaj WebSocket, usuń tokeny i cache i przejdź do logowania. Nie wywołuj wylogowania, bo sesja już nie istnieje.
- Rozmówca może usunąć konto w trakcie: 404 na rozmowie, profilu i ogłoszeniu obsłuż komunikatem i odświeżeniem listy.

## Czego nie ma w API

„Pisze…”, usuwania i edycji wiadomości, powodu odrzucenia własnego ogłoszenia. Nie rób atrap. Zdjęcia w czacie i powiadomienia push opisuje `chat/prompt.md`.

## Odbiór

Na dwóch urządzeniach z różnymi kontami sprawdź:

- [ ] ogłoszenie → profil autora → jego inne ogłoszenie → powrót
- [ ] profil bez zdjęcia i klasy, bez ogłoszeń, z ponad 20 ogłoszeniami oraz 404
- [ ] wiadomości w obie strony na żywo i „przeczytane”
- [ ] tryb samolotowy i powrót: nic nie brakuje i nic się nie powtarza
- [ ] ponowienie nieudanej wiadomości, powrót aplikacji z tła, wylogowanie
- [ ] rozmowę po usunięciu ogłoszenia
- [ ] blokadę widzianą z obu stron i odblokowanie
- [ ] zgłoszenie osoby, ogłoszenia i rozmowy oraz ponowne zgłoszenie tego samego
- [ ] usunięcie konta: zły kod, dobry kod, ponowna rejestracja na ten sam adres
- [ ] dodanie ogłoszenia w nowej kategorii z nowym filtrem każdego typu

Na końcu wypisz, co zrobiłeś, czego nie udało się sprawdzić i czego brakuje w API.

**Gdy telefon nie łączy się z backendem:** `localhost` oznacza telefon. Użyj adresu IP komputera w tej samej sieci (emulator Androida: `10.0.2.2`), a backend uruchom przez `fastapi dev main.py --host 0.0.0.0`.
