"""Слой работы с SQLite для приложения «Полка»."""

from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "shelf.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS shelves (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    photo       TEXT    NOT NULL,
    img_w       INTEGER NOT NULL DEFAULT 0,
    img_h       INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS candidates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    shelf_id    INTEGER NOT NULL REFERENCES shelves(id) ON DELETE CASCADE,
    x           REAL,
    y           REAL,
    w           REAL,
    h           REAL,
    color       TEXT,
    used        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS books (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    shelf_id    INTEGER NOT NULL REFERENCES shelves(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL,
    author      TEXT,
    genre       TEXT,
    year        INTEGER,
    status      TEXT    NOT NULL DEFAULT 'unread',
    rating      INTEGER NOT NULL DEFAULT 0,
    note        TEXT,
    color       TEXT    NOT NULL DEFAULT '#6b5b4a',
    x           REAL,
    y           REAL,
    w           REAL,
    h           REAL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_books_shelf ON books(shelf_id);
CREATE INDEX IF NOT EXISTS idx_cand_shelf  ON candidates(shelf_id);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------ shelves

def list_shelves(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT s.*, COUNT(b.id) AS book_count
        FROM shelves s
        LEFT JOIN books b ON b.shelf_id = s.id
        GROUP BY s.id
        ORDER BY s.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_shelf(conn: sqlite3.Connection, shelf_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM shelves WHERE id = ?", (shelf_id,)).fetchone()
    return dict(row) if row else None


def create_shelf(conn: sqlite3.Connection, name: str, photo: str, img_w: int, img_h: int) -> int:
    cur = conn.execute(
        "INSERT INTO shelves (name, photo, img_w, img_h) VALUES (?, ?, ?, ?)",
        (name, photo, img_w, img_h),
    )
    conn.commit()
    return int(cur.lastrowid)


def delete_shelf(conn: sqlite3.Connection, shelf_id: int) -> bool:
    cur = conn.execute("DELETE FROM shelves WHERE id = ?", (shelf_id,))
    conn.commit()
    return cur.rowcount > 0


# --------------------------------------------------------------- candidates

def replace_candidates(conn: sqlite3.Connection, shelf_id: int, spines: list[dict]) -> int:
    conn.execute("DELETE FROM candidates WHERE shelf_id = ? AND used = 0", (shelf_id,))
    conn.executemany(
        "INSERT INTO candidates (shelf_id, x, y, w, h, color) VALUES (?, ?, ?, ?, ?, ?)",
        [(shelf_id, s["x"], s["y"], s["w"], s["h"], s["color"]) for s in spines],
    )
    conn.commit()
    return len(spines)


def list_candidates(conn: sqlite3.Connection, shelf_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM candidates WHERE shelf_id = ? AND used = 0 ORDER BY id",
        (shelf_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def use_candidate(conn: sqlite3.Connection, shelf_id: int, candidate_id: int) -> None:
    conn.execute(
        "UPDATE candidates SET used = 1 WHERE id = ? AND shelf_id = ?",
        (candidate_id, shelf_id),
    )
    conn.commit()


# -------------------------------------------------------------------- books

def books_for_shelf(conn: sqlite3.Connection, shelf_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM books WHERE shelf_id = ? ORDER BY sort_order, x, id",
        (shelf_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def add_book(conn: sqlite3.Connection, shelf_id: int, data: dict) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM books WHERE shelf_id = ?",
        (shelf_id,),
    ).fetchone()
    sort_order = int(row["n"])
    cur = conn.execute(
        """
        INSERT INTO books (shelf_id, title, author, genre, year, status, rating, note,
                           color, x, y, w, h, sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shelf_id,
            data["title"],
            data.get("author"),
            data.get("genre"),
            data.get("year"),
            data.get("status", "unread"),
            data.get("rating", 0),
            data.get("note"),
            data.get("color", "#6b5b4a"),
            data.get("x"),
            data.get("y"),
            data.get("w"),
            data.get("h"),
            sort_order,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


ALLOWED_BOOK_FIELDS = {
    "title", "author", "genre", "year", "status", "rating", "note",
    "color", "x", "y", "w", "h", "sort_order",
}


def update_book(conn: sqlite3.Connection, book_id: int, data: dict) -> bool:
    fields = {k: v for k, v in data.items() if k in ALLOWED_BOOK_FIELDS}
    if not fields:
        return False
    assignments = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [book_id]
    cur = conn.execute(f"UPDATE books SET {assignments} WHERE id = ?", values)
    conn.commit()
    return cur.rowcount > 0


def delete_book(conn: sqlite3.Connection, book_id: int) -> bool:
    cur = conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
    conn.commit()
    return cur.rowcount > 0


def get_book(conn: sqlite3.Connection, book_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    return dict(row) if row else None


# -------------------------------------------------------------------- stats

def stats_for_shelf(conn: sqlite3.Connection, shelf_id: int) -> dict:
    total = conn.execute(
        "SELECT COUNT(*) AS n FROM books WHERE shelf_id = ?", (shelf_id,)
    ).fetchone()["n"]
    by_status = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM books WHERE shelf_id = ? GROUP BY status",
        (shelf_id,),
    )}
    authors = conn.execute(
        "SELECT COUNT(DISTINCT author) AS n FROM books WHERE shelf_id = ? "
        "AND author IS NOT NULL AND TRIM(author) != ''",
        (shelf_id,),
    ).fetchone()["n"]
    genres = [
        dict(r) for r in conn.execute(
            "SELECT genre, COUNT(*) AS n FROM books WHERE shelf_id = ? "
            "AND genre IS NOT NULL AND TRIM(genre) != '' "
            "GROUP BY genre ORDER BY n DESC, genre",
            (shelf_id,),
        )
    ]
    top_authors = [
        dict(r) for r in conn.execute(
            "SELECT author, COUNT(*) AS n FROM books WHERE shelf_id = ? "
            "AND author IS NOT NULL AND TRIM(author) != '' "
            "GROUP BY author ORDER BY n DESC, author LIMIT 5",
            (shelf_id,),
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
