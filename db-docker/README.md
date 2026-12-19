# Lokalna baza MySQL

Z katalogu backendu uruchom:

```sh
docker compose -f db-docker/docker-compose.yml up -d --wait mysql
```

Połączenie: `127.0.0.1:3306`, baza `listing_app`, użytkownik `app`, hasło `password`.
Lokalne hasło administratora: `local-root-password`.
Można nadpisać dane przez zmienne środowiskowe `MYSQL_USER`, `MYSQL_PASSWORD`
i `MYSQL_ROOT_PASSWORD` przed pierwszym uruchomieniem.

Plik `../schema.sql` jest importowany automatycznie przy pierwszej inicjalizacji
pustego wolumenu `mysql_data`. Kolejne uruchomienia zachowują dane i nie powtarzają
importu. Skrypt tworzy puste tabele; nie zawiera danych użytkowników.
Zmiana `schema.sql` wymaga ręcznej migracji albo usunięcia wolumenu
(`docker compose -f db-docker/docker-compose.yml down -v`, kasuje dane).

Zatrzymanie MySQL z zachowaniem danych:

```sh
docker compose -f db-docker/docker-compose.yml stop mysql
```
