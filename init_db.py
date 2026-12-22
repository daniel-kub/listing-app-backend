"""Przygotowanie bazy przed wdrożeniem (preDeploy w .railway/railway.ts): `python init_db.py`.

Pusta baza dostaje schema.sql. Baza z kompletem tabel zostaje bez zmian. Gdy części tabel brakuje,
skrypt kończy się błędem i zatrzymuje wdrożenie — migracje z db-docker/migrations/ są ręczne.
Nowych kolumn w istniejących tabelach skrypt nie wykrywa.
"""
import os
import re
import sys
import time
from pathlib import Path

import mysql.connector  # type: ignore

SCHEMA = Path(__file__).parent / "schema.sql"
CONNECT_ATTEMPTS = 30  # przy pierwszym wdrożeniu MySQL może jeszcze startować


def init(connection) -> str:
    schema = SCHEMA.read_text(encoding="utf-8")
    expected = set(re.findall(r"^CREATE TABLE (\w+)", schema, re.MULTILINE))
    with connection.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        missing = expected - {row[0] for row in cursor.fetchall()}
        if not missing:
            return "Baza ma wszystkie tabele, nic do zrobienia."
        if missing != expected:
            raise RuntimeError(f"W bazie brakuje tabel: {', '.join(sorted(missing))}. "
                               "Uruchom brakujące migracje z db-docker/migrations/.")
        cursor.execute(schema)
        while cursor.nextset():
            pass
    connection.commit()
    return f"Załadowano schema.sql ({len(expected)} tabel)."


def _connect():
    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            return mysql.connector.connect(
                host=os.environ["DB_HOST"], user=os.environ["DB_USER"],
                password=os.environ["DB_PASSWORD"], database=os.environ["DB_DB"], connection_timeout=5,
            )
        except mysql.connector.Error as exc:
            if attempt == CONNECT_ATTEMPTS:
                raise
            print(f"MySQL jeszcze nie odpowiada ({exc}), ponawiam…", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    try:
        print(init(_connect()))
    except RuntimeError as error:
        sys.exit(str(error))
