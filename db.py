"""Слой работы с SQLite для приложения «Полка».

Одна полка — таблица книг. Каждая книга помнит цвет корешка, пропорции
и фотографию, с которой была добавлена.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "shelf.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    author      TEXT,
    genre       TEXT,
    year        INTEGER,
    status      TEXT    NOT NULL DEFAULT 'unread',
    rating      INTEGER NOT NULL DEFAULT 0,
    note        TEXT,
    color       TEXT    NOT NULL DEFAULT '#6b5b4a',
    ocr_text    TEXT,
    photo       TEXT,
    cover       TEXT,
    aspect      REAL    NOT NULL DEFAULT 0.12,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # migration: cover column
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(books)").fetchall()}
        if "cover" not in cols:
            conn.execute("ALTER TABLE books ADD COLUMN cover TEXT")
        conn.commit()
    finally:
        conn.close()


def list_books(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM books ORDER BY sort_order, id"
    ).fetchall()
    return [dict(r) for r in rows]


def get_book(conn: sqlite3.Connection, book_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    return dict(row) if row else None


def add_book(conn: sqlite3.Connection, data: dict) -> dict:
    row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM books").fetchone()
    sort_order = int(row["n"])
    cur = conn.execute(
        """
        INSERT INTO books (title, author, genre, year, status, rating, note,
                           color, ocr_text, photo, cover, aspect, sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["title"],
            data.get("author"),
            data.get("genre"),
            data.get("year"),
            data.get("status", "unread"),
            data.get("rating", 0),
            data.get("note"),
            data.get("color", "#6b5b4a"),
            data.get("ocr_text"),
            data.get("photo"),
            data.get("cover"),
            data.get("aspect", 0.12),
            sort_order,
        ),
    )
    conn.commit()
    return get_book(conn, int(cur.lastrowid))


ALLOWED_FIELDS = {
    "title", "author", "genre", "year", "status", "rating", "note",
    "color", "ocr_text", "photo", "cover", "aspect",
}


def update_book(conn: sqlite3.Connection, book_id: int, data: dict) -> dict | None:
    fields = {k: v for k, v in data.items() if k in ALLOWED_FIELDS}
    if fields:
        assignments = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(
            f"UPDATE books SET {assignments} WHERE id = ?",
            list(fields.values()) + [book_id],
        )
        conn.commit()
    return get_book(conn, book_id)


def delete_book(conn: sqlite3.Connection, book_id: int) -> dict | None:
    book = get_book(conn, book_id)
    if book:
        conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
        conn.commit()
    return book


def reorder_books(conn: sqlite3.Connection, ids: list[int]) -> list[dict]:
    """Переставляет книги по списку id. Проверяет, что это те же книги."""
    rows = conn.execute("SELECT id FROM books ORDER BY sort_order, id").fetchall()
    existing = [int(r["id"]) for r in rows]
    if sorted(ids) != sorted(existing) or len(ids) != len(existing):
        raise ValueError("Список книг не совпадает с текущей полкой")
    conn.execute("BEGIN")
    try:
        for order, book_id in enumerate(ids, start=1):
            conn.execute("UPDATE books SET sort_order = ? WHERE id = ?", (order, int(book_id)))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return list_books(conn)


def stats(conn: sqlite3.Connection) -> dict:
    total = conn.execute("SELECT COUNT(*) AS n FROM books").fetchone()["n"]
    by_status = {
        r["status"]: r["n"]
        for r in conn.execute("SELECT status, COUNT(*) AS n FROM books GROUP BY status")
    }
    authors = conn.execute(
        "SELECT COUNT(DISTINCT author) AS n FROM books "
        "WHERE author IS NOT NULL AND TRIM(author) != ''"
    ).fetchone()["n"]
    genres = [
        dict(r) for r in conn.execute(
            "SELECT genre, COUNT(*) AS n FROM books "
            "WHERE genre IS NOT NULL AND TRIM(genre) != '' "
            "GROUP BY genre ORDER BY n DESC, genre"
        )
    ]
    top_authors = [
        dict(r) for r in conn.execute(
            "SELECT author, COUNT(*) AS n FROM books "
            "WHERE author IS NOT NULL AND TRIM(author) != '' "
            "GROUP BY author ORDER BY n DESC, author LIMIT 8"
        )
    ]
    return {
        "total": total,
        "read": by_status.get("read", 0),
        "reading": by_status.get("reading", 0),
        "unread": by_status.get("unread", 0),
        "authors": authors,
        "genres": genres,
        "top_authors": top_authors,
    }
