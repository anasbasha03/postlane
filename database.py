import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row


load_dotenv()


class DatabaseConfigurationError(RuntimeError):
    """Raised when required database settings are missing."""


def get_db_connection() -> psycopg.Connection:
    """Create a PostgreSQL connection using settings from .env."""
    settings = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
    }
    missing_settings = [name for name, value in settings.items() if not value]

    if missing_settings:
        raise DatabaseConfigurationError("Required database settings are missing.")

    return psycopg.connect(
        **settings,
        connect_timeout=5,
        options='-c statement_timeout=60000',
        row_factory=dict_row,
    )
