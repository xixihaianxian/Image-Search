"""Initialize the default SQLite database without clearing existing records."""

from contextlib import closing
from pathlib import Path
import os
import sqlite3


def initialize_database(database: Path) -> None:
    schema = Path(__file__).with_name("initialize_database.sql")
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(schema.read_text(encoding="utf-8"))


if __name__ == "__main__":
    database = Path(os.environ.get("IMAGESEARCH_DB_PATH", Path(__file__).with_name("image_search.db")))
    initialize_database(database)
