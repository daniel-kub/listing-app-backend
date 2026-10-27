# Lokalna baza MySQL

Z katalogu backendu uruchom:

```sh
docker compose -f db-docker/docker-compose.yml up -d --wait mysql
```

Połączenie: `127.0.0.1:3306`, baza `listing_app`, użytkownik `app`, hasło `password`.
Lokalne hasło administratora: `local-root-password`.
Można nadpisać dane przez zmienne środowiskowe `MYSQL_USER`, `MYSQL_PASSWORD`
i `MYSQL_ROOT_PASSWORD` przed pierwszym uruchomieniem.

Plik `../listing.sql` jest importowany automatycznie przy pierwszej inicjalizacji
pustego wolumenu `mysql_data`. Kolejne uruchomienia zachowują dane i nie powtarzają
importu. Skrypt tworzy sześć pustych tabel; nie zawiera danych użytkowników.

Zatrzymanie MySQL z zachowaniem danych:

```sh
docker compose -f db-docker/docker-compose.yml stop mysql
```

Kod `main.py` nadal używa sterownika PostgreSQL (`psycopg`); korzystanie z MySQL
w API wymaga osobnej zmiany warstwy połączenia.
