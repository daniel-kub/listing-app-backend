import os
from contextlib import contextmanager
from threading import BoundedSemaphore

from dotenv import load_dotenv
from mysql.connector.pooling import MySQLConnectionPool

load_dotenv()

_POOL_SIZE = 5
_pool = MySQLConnectionPool(
    pool_name="listing_app",
    pool_size=_POOL_SIZE,
    host=os.getenv("DB_HOST"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    database=os.getenv("DB_DB"),
    autocommit=True,
)
_available = BoundedSemaphore(_POOL_SIZE)


@contextmanager
def cursor(*, transaction=False, dictionary=False):
    # Wait for a free connection when all pool connections are in use.
    with _available, _pool.get_connection() as connection:
        if transaction:
            connection.start_transaction()
        try:
            with connection.cursor(buffered=True, dictionary=dictionary) as db_cursor:
                yield db_cursor
            if transaction:
                connection.commit()
        except BaseException:
            if transaction:
                connection.rollback()
            raise
