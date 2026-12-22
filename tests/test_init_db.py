"""init_db.py na osobnej, tymczasowej bazie w testowym MySQL-u."""
import uuid

import mysql.connector
import pytest

import init_db
from conftest import TEST_PORT


@pytest.fixture
def empty_db():
    name = f"init_{uuid.uuid4().hex}"
    connection = mysql.connector.connect(host="127.0.0.1", port=TEST_PORT, user="root", password="test-root")
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE {name}")
        cursor.execute(f"USE {name}")
    yield connection
    with connection.cursor() as cursor:
        cursor.execute(f"DROP DATABASE {name}")
    connection.close()


def test_init_db(empty_db):
    assert "Załadowano" in init_db.init(empty_db)
    with empty_db.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM filters")
        filters = cursor.fetchone()[0]
        assert filters > 0

        assert "nic do zrobienia" in init_db.init(empty_db)
        cursor.execute("SELECT COUNT(*) FROM filters")
        assert cursor.fetchone()[0] == filters

        cursor.execute("DROP TABLE reports")
    with pytest.raises(RuntimeError, match="reports"):
        init_db.init(empty_db)
