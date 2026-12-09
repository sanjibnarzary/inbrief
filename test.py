import sqlite3
import sys


database = sys.argv[1] if len(sys.argv) > 1 else "news.db"

with sqlite3.connect(database) as connection:
    cursor = connection.cursor()

    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    tables = [row[0] for row in cursor.fetchall()]

    if not tables:
        print(f"No tables found in {database}")
    else:
        for table in tables:
            cursor.execute(f'SELECT * FROM "{table}"')
            rows = cursor.fetchall()
            columns = [description[0] for description in cursor.description]

            print(f"\nTable: {table}")
            print(" | ".join(columns))
            for row in rows:
                print(" | ".join("NULL" if value is None else str(value) for value in row))
