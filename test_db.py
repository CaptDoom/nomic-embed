"""Quick inspection utility for the redesigned SQLite database."""

import sqlite3


def main():
    with sqlite3.connect("database/emails.db") as connection:
        cursor = connection.cursor()
        for table in (
            "emails", "email_body", "relationships", "attachments",
            "processing_logs", "summary_cache",
        ):
            cursor.execute(f"SELECT * FROM {table}")
            print(f"{table}: {cursor.fetchall()}")


if __name__ == "__main__":
    main()
