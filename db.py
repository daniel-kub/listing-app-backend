from contextlib import contextmanager
from threading import BoundedSemaphore

from mysql.connector.pooling import MySQLConnectionPool  # type: ignore

import config

_POOL_SIZE = 5
_pool = MySQLConnectionPool(
    pool_name="listing_app",
    pool_size=_POOL_SIZE,
    host=config.DB_HOST,
    user=config.DB_USER,
    password=config.DB_PASSWORD,
    database=config.DB_NAME,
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
