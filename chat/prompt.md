# Zadanie: czat w aplikacji mobilnej (React Native)

Dodaj czat między kupującym a autorem ogłoszenia. Backend jest gotowy, nie zmieniaj go. Najpierw przejrzyj projekt i użyj istniejącego klienta API, odświeżania tokenu, nawigacji i stylów. Teksty w interfejsie po polsku. WebSocket jest wbudowany w React Native, nie dodawaj do niego biblioteki (backend nie używa Socket.IO).

**Rób to etapami i po każdym sprawdź, że działa.** Etapy 1 i 2 dają działający czat bez WebSocketa.

## Jedna zasada, która wszystko upraszcza

**Wysyłasz i pobierasz przez zwykłe REST. WebSocket tylko odbiera** informacje, że coś się zmieniło. Gdy gniazdo padnie, nic nie ginie: po powrocie dociągasz brakujące wiadomości przez REST.

## REST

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
| `POST /api/chat/{id}/messages/image` | Zdjęcie, `multipart/form-data`: plik `image` (JPEG/PNG/WebP, do 10 MB), opcjonalne `body` (podpis) i `client_id` → 201 `Message` |
| `POST /api/chat/image` | Pierwsza wiadomość ze zdjęciem: to samo i `listing_id` |
| `GET /api/chat/{id}/messages/{message_id}/image` | Plik WebP; wymaga nagłówka `Authorization` |
| `PUT /api/chat/{id}/read` | `{"message_id"}`: przeczytane do tej wiadomości włącznie → 204 bez body |

`items` z wiadomościami są **zawsze od najstarszej do najnowszej**.

```ts
interface Message {
  id: number;                 // rośnie; po nim sortuj
  conversation_id: string;
  client_id: string | null;
  body: string;               // do 2000 znaków, zwykły tekst; pusty tylko przy zdjęciu bez podpisu
  image: { url: string; width: number; height: number } | null; // ścieżka względna, pobieranie z tokenem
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
| 429 | `TOO_MANY_MESSAGES`: limit 30 wiadomości na minutę 20 nowych rozmów i 100 zdjęć na godzinę, nagłówek `Retry-After` w sekundach |
| 422 | Pusta albo za długa wiadomość (`detail` jest wtedy listą), `INVALID_IMAGE` |
| 413 | `IMAGE_TOO_LARGE` |

## WebSocket: `/api/chat/ws`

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

## Etapy

### 1. Lista i ekran rozmowy (tylko REST)

- Zakładka „Wiadomości”: zdjęcie i nick rozmówcy, nazwa ogłoszenia, ostatnia wiadomość (własna z „Ty: ”), czas, liczba nieprzeczytanych.
- Ekran rozmowy: `FlatList` z `inverted` (odwróć kolejność danych), starsze wiadomości przez `before`, pole tekstowe nad klawiaturą, na górze pasek ogłoszenia. Przy `is_available: false` pasek jest nieklikalny z dopiskiem „Ogłoszenie niedostępne”.
- Po wejściu i po każdej nowej wiadomości na otwartym ekranie wywołaj `PUT …/read` z najwyższym `id`.
- Stany: ładowanie, pusta lista, błąd z „Spróbuj ponownie”.

### 2. Wysyłanie i „Napisz” przy ogłoszeniu

- Dla każdej wiadomości utwórz raz UUID `client_id`. Pokaż ją od razu jako „Wysyłanie…”, a po odpowiedzi podmień na wersję z serwera.
- Przy błędzie sieci pokaż „Nie wysłano. Ponów”. Ponowienie używa **tego samego** `client_id`: backend nie utworzy duplikatu.
- Na ogłoszeniu przycisk „Napisz” (ukryty przy `is_mine`): sprawdź `GET /api/chat?listing_id=…`. Jest rozmowa: otwórz ją. Nie ma: otwórz pusty ekran, a rozmowę utworzy pierwsza wiadomość przez `POST /api/chat`; `conversation_id` weź z odpowiedzi.

### 3. WebSocket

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

### 4. Blokowanie i zgłaszanie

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

## Powiadomienia push (Android, FCM)

- `PUT /api/user/push-token` z `{"token"}` (natywny token FCM) po zalogowaniu i po każdej zmianie tokenu, `DELETE` wyłącza → 204. Token należy do sesji, więc wylogowanie też go wyłącza.
- Powiadomienie ma tytuł (nick), treść, kanał `messages` i `data`: `{type: "message", conversation_id, message_id, tag}`. Nowsza wiadomość zastępuje powiadomienie z tej samej rozmowy.

## Usunięte konta

Gdy rozmówca usunie konto, cała rozmowa znika bez zdarzenia w WebSockecie. Po 404 `CONVERSATION_NOT_FOUND` zamknij ekran rozmowy, pokaż `message` i odśwież listę.

## Czego nie ma w API

„Pisze…”, usuwania i edycji wiadomości. Nie rób atrap.

## Odbiór

Na dwóch urządzeniach z różnymi kontami sprawdź: wiadomość w obie strony na żywo, „przeczytane”, tryb samolotowy i powrót (nic nie brakuje, nic się nie powtarza), ponowienie nieudanej wiadomości, powrót z tła, wylogowanie, usunięte ogłoszenie. Na końcu wypisz, co zrobiłeś i czego nie udało się sprawdzić.

**Gdy nie łączy się z telefonu:** `localhost` oznacza telefon. Użyj adresu IP komputera w sieci (emulator Androida: `10.0.2.2`), a backend uruchom przez `fastapi dev main.py --host 0.0.0.0`.
