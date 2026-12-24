"""Initialize the local ImageSearch SQLite database without extra dependencies."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


DATABASE_DIR = Path(__file__).resolve().parent


def initialize_database(db_path: Path) -> None:
    schema = (DATABASE_DIR / "initialize_database.sql").read_text(encoding="utf-8")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.executescript(schema)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=DATABASE_DIR / "image_search.db",
                        help="SQLite file to initialize (default: database/image_search.db)")
    args = parser.parse_args()
    db_path = args.db_path.resolve()
    initialize_database(db_path)
    print(f"Database initialized: {db_path}")


if __name__ == "__main__":
    main()
