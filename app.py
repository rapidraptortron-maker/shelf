"""«Полка» — цифровой двойник книжной полки.

Одна полка. Добавляешь книгу по фото корешка: приложение находит корешок,
распознаёт текст (OCR), забирает цвет и пропорции — книга появляется
на интерактивной 2D-полке.

Запуск:  .venv/bin/python app.py   →  http://127.0.0.1:5000
"""

from __future__ import annotations

import base64
import html
import json
import re
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from flask import (
    Flask, Response, abort, flash, jsonify, redirect,
    render_template, request, url_for,
)

import db
import ocr
from book_detect import crop_spine, find_spines

BASE_DIR = Path(__file__).resolve().parent
PHOTO_DIR = BASE_DIR / "static" / "uploads" / "books"
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD = 30 * 1024 * 1024
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PHOTO_RE = re.compile(r"^[0-9a-f]{32}\.jpg$")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.secret_key = "shelf-local-dev-key"

db.init_db()
PHOTO_DIR.mkdir(parents=True, exist_ok=True)


# ----------------------------------------------------------------- helpers

def _clamp(value, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clean_book_payload(raw: dict, partial: bool = False) -> tuple[dict, str | None]:
    """Проверяет и нормализует данные книги. Возвращает (payload, ошибка)."""
    data: dict = {}

    def text(key: str, limit: int) -> str | None:
        value = raw.get(key)
        if value is None:
            return None
        return str(value).strip()[:limit]

    title = text("title", 300)
    if not partial or "title" in raw:
        if not title:
            return {}, "Название книги не может быть пустым"
        data["title"] = title

    for key, limit in (("author", 200), ("genre", 100), ("note", 2000), ("ocr_text", 400)):
        if key in raw:
            data[key] = text(key, limit) or None

    if "status" in raw:
        status = text("status", 20)
        data["status"] = status if status in {"unread", "reading", "read"} else "unread"

    if "rating" in raw:
        try:
            data["rating"] = max(0, min(5, int(raw.get("rating") or 0)))
        except (TypeError, ValueError):
            data["rating"] = 0

    if "year" in raw:
        try:
            year = int(raw.get("year") or 0)
            data["year"] = year if 0 < year <= 2100 else None
        except (TypeError, ValueError):
            data["year"] = None

    if "color" in raw:
        color = str(raw.get("color") or "")
        data["color"] = color if COLOR_RE.match(color) else "#6b5b4a"

    if "aspect" in raw:
        try:
            data["aspect"] = round(_clamp(float(raw.get("aspect") or 0.12), 0.04, 0.6), 4)
        except (TypeError, ValueError):
            data["aspect"] = 0.12

    if "photo" in raw:
        photo = str(raw.get("photo") or "")
        if PHOTO_RE.match(photo) and (PHOTO_DIR / photo).exists():
            data["photo"] = photo
        else:
            data["photo"] = None

    if "cover" in raw:
        cover = str(raw.get("cover") or "").strip()
        if PHOTO_RE.match(cover) and (PHOTO_DIR / cover).exists():
            data["cover"] = cover
        elif cover.startswith("https://covers.openlibrary.org/") or cover.startswith("https://books.google.com/"):
            data["cover"] = cover  # will be downloaded on save
        elif cover == "":
            data["cover"] = None
        else:
            # ignore unknown external URLs for safety
            data["cover"] = None

    return data, None


def _median_color(bgr: np.ndarray) -> str:
    """Медианный цвет области (устойчив к бликам и теням)."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    v, s = hsv[:, :, 2], hsv[:, :, 1]
    mask = ~((v > 245) & (s < 25))
    pixels = bgr[mask] if mask.any() else bgr.reshape(-1, 3)
    if pixels.size == 0:
        pixels = bgr.reshape(-1, 3)
    b, g, r = np.median(pixels, axis=0).astype(int)
    return f"#{r:02x}{g:02x}{b:02x}"


def _preview_data_url(img: np.ndarray, max_side: int = 900, quality: int = 72) -> str:
    """JPEG-превью фото (data URL) для ручной обводки рамки."""
    h, w = img.shape[:2]
    scale = min(1.0, max_side / float(max(h, w)))
    preview = img
    if scale < 1.0:
        preview = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _parse_box(raw: str | None, width: int, height: int) -> tuple[int, int, int, int] | None:
    """Парсит нормализованную рамку x1,y1,x2,y2 (0..1) в пиксели изображения."""
    if not raw:
        return None
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        return None
    try:
        x1n, y1n, x2n, y2n = (float(p) for p in parts)
    except ValueError:
        return None
    x1n, x2n = sorted((_clamp(x1n, 0.0, 1.0), _clamp(x2n, 0.0, 1.0)))
    y1n, y2n = sorted((_clamp(y1n, 0.0, 1.0), _clamp(y2n, 0.0, 1.0)))
    x1, x2 = int(round(x1n * width)), int(round(x2n * width))
    y1, y2 = int(round(y1n * height)), int(round(y2n * height))
    # минимум 24px по каждой стороне
    if x2 - x1 < 24 or y2 - y1 < 24:
        return None
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    if x2 - x1 < 24 or y2 - y1 < 24:
        return None
    return x1, y1, x2, y2


def _box_norm(box: tuple[int, int, int, int], width: int, height: int) -> dict:
    x1, y1, x2, y2 = box
    return {
        "x1": round(x1 / width, 5),
        "y1": round(y1 / height, 5),
        "x2": round(x2 / width, 5),
        "y2": round(y2 / height, 5),
    }


def _save_crop(img: np.ndarray, max_side: int = 1400) -> str:
    """Сохраняет вырезку корешка в JPEG и возвращает имя файла."""
    h, w = img.shape[:2]
    scale = min(1.0, max_side / float(max(h, w)))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.jpg"
    ok = cv2.imwrite(str(PHOTO_DIR / filename), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ValueError("Не удалось сохранить фото на диск")
    return filename


def _download_cover(url: str) -> str | None:
    """Скачивает обложку по URL и сохраняет локально. Возвращает имя файла."""
    if not (url.startswith("https://covers.openlibrary.org/") or url.startswith("https://books.google.com/")):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ShelfApp/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read(2 * 1024 * 1024 + 1)
        if not data or len(data) > 2 * 1024 * 1024:
            return None
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        return _save_crop(img, max_side=800)
    except Exception:
        return None


def _resolve_cover(data: dict) -> None:
    """Если cover — внешний URL, скачивает и заменяет на локальный файл."""
    cover = data.get("cover")
    if isinstance(cover, str) and cover.startswith("https://"):
        local = _download_cover(cover)
        data["cover"] = local


_SMALL_WORDS = {
    "и", "в", "на", "с", "по", "из", "от", "до", "для", "о", "об", "у", "к",
    "не", "ни", "а", "но", "или", "при", "про", "без", "над", "под", "за",
    "во", "со", "ко", "the", "of", "and", "in", "on", "to",
}

_LOOKALIKE_FROM = "ABCEHKMOPTXYacekmoptxy"
_LOOKALIKE_TO = "АВСЕНКМОРТХУасекмортху"


def _fix_lookalikes(text: str) -> str:
    """Чинит латинские буквы-двойники в русском тексте: «TOM» → «ТОМ»."""
    cyrillic = sum(1 for c in text if "А" <= c <= "я" or c in "Ёё")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if cyrillic <= latin:
        return text

    table = str.maketrans(_LOOKALIKE_FROM, _LOOKALIKE_TO)

    def replace(match: re.Match) -> str:
        word = match.group(0)
        if all(ch in _LOOKALIKE_FROM for ch in word):
            return word.translate(table)
        return word

    return re.sub(r"[A-Za-z]+", replace, text)


def _smart_title(text: str) -> str:
    """Приводит распознанную строку к аккуратному виду.

    Корешки часто набраны капсом — переводим в обычный регистр, но
    капитализируем слова.
    """
    text = re.sub(r"\s+", " ", text or "").strip(" .,:;-—|/")
    if not text:
        return ""

    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        words = []
        for i, word in enumerate(text.lower().split(" ")):
            bare = word.strip(".,:;!?»«()")
            if i > 0 and bare in _SMALL_WORDS:
                words.append(word)
            elif word:
                words.append(word[0].upper() + word[1:])
            else:
                words.append(word)
        text = " ".join(words)

    return text[:160]


def _hex_shade(color: str, amount: float) -> str:
    """Осветляет (amount > 0) или затемняет (amount < 0) hex-цвет."""
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    if amount >= 0:
        r, g, b = (int(c + (255 - c) * amount) for c in (r, g, b))
    else:
        r, g, b = (int(c * (1 + amount)) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _luminance(color: str) -> float:
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ink_for(color: str) -> str:
    return "#f6efe2" if _luminance(color) < 0.55 else "#2a2017"


def _plural_word(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not (12 <= n100 <= 14):
        return few
    return many


def _spine_width(aspect: float, row_h: int) -> int:
    aspect = _clamp(aspect or 0.12, 0.05, 0.5)
    return int(round(_clamp(row_h * aspect * 2.6, 30, 100)))


# ------------------------------------------------------------------- pages

@app.get("/")
def index():
    conn = db.connect()
    try:
        books = db.list_books(conn)
        stats = db.stats(conn)
    finally:
        conn.close()
    return render_template(
        "index.html",
        books=books,
        stats=stats,
        ocr_available=ocr.available(),
    )


# --------------------------------------------------------------- recognition

@app.post("/api/recognize")
def api_recognize():
    upload = request.files.get("photo")
    if upload is None or not upload.filename:
        return jsonify(error="Фото не выбрано"), 400

    ext = Path(upload.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        return jsonify(error="Поддерживаются JPG, PNG и WebP"), 400

    raw = upload.read()
    if not raw:
        return jsonify(error="Файл пустой"), 400

    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return jsonify(error="Не удалось прочитать изображение"), 400

    h, w = img.shape[:2]
    scale = min(1.0, 1600.0 / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    manual = _parse_box(request.form.get("box"), img.shape[1], img.shape[0])
    if manual is not None:
        x1, y1, x2, y2 = manual
        crop = img[y1:y2, x1:x2].copy()
        box = manual
        detected = True
        mode = "manual"
    else:
        crop, box = crop_spine(img)
        detected = (box[2] - box[0]) < img.shape[1] or (box[3] - box[1]) < img.shape[0]
        mode = "auto"

    result = ocr.read_spine(crop)
    raw_text = _fix_lookalikes(result["text"])
    text = ocr.correct_words(raw_text)
    title = _smart_title(text)

    if result["rotation"] in (90, 270):
        crop = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)

    color = _median_color(crop)
    aspect = min(crop.shape[:2]) / float(max(crop.shape[:2]))
    filename = _save_crop(crop)

    return jsonify(
        photo=filename,
        url=url_for("static", filename=f"uploads/books/{filename}"),
        preview=_preview_data_url(img),
        box=_box_norm(box, img.shape[1], img.shape[0]),
        text=text,
        raw_text=raw_text,
        title=title,
        author="",
        color=color,
        aspect=round(_clamp(aspect, 0.04, 0.6), 4),
        detected=detected,
        mode=mode,
        ocr=bool(title),
    )


@app.post("/api/recognize_batch")
def api_recognize_batch():
    """Находит несколько корешков на одном фото и распознаёт каждый."""
    upload = request.files.get("photo")
    if upload is None or not upload.filename:
        return jsonify(error="Фото не выбрано"), 400

    ext = Path(upload.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        return jsonify(error="Поддерживаются JPG, PNG и WebP"), 400

    raw = upload.read()
    if not raw:
        return jsonify(error="Файл пустой"), 400

    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return jsonify(error="Не удалось прочитать изображение"), 400

    h, w = img.shape[:2]
    scale = min(1.0, 1600.0 / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    boxes = find_spines(img, max_count=12)
    fallback_single = False
    if not boxes:
        # fallback to single detection
        crop, box = crop_spine(img)
        boxes = [box]
        fallback_single = True

    items = []
    for box in boxes:
        x1, y1, x2, y2 = box
        # guard
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(img.shape[1], x2), min(img.shape[0], y2)
        if x2 - x1 < 24 or y2 - y1 < 24:
            continue
        crop = img[y1:y2, x1:x2].copy()

        result = ocr.read_spine(crop)
        raw_text = _fix_lookalikes(result["text"])
        text = ocr.correct_words(raw_text)
        title = _smart_title(text)

        crop_rot = crop
        if result["rotation"] in (90, 270):
            crop_rot = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)

        color = _median_color(crop_rot)
        aspect = min(crop_rot.shape[:2]) / float(max(crop_rot.shape[:2]))
        filename = _save_crop(crop_rot)

        detected = not (fallback_single and (box[2] - box[0]) >= img.shape[1] - 2 and (box[3] - box[1]) >= img.shape[0] - 2)
        items.append({
            "photo": filename,
            "url": url_for("static", filename=f"uploads/books/{filename}"),
            "box": _box_norm((x1, y1, x2, y2), img.shape[1], img.shape[0]),
            "text": text,
            "raw_text": raw_text,
            "title": title,
            "author": "",
            "color": color,
            "aspect": round(_clamp(aspect, 0.04, 0.6), 4),
            "detected": detected,
            "ocr": bool(title),
        })

    return jsonify(
        preview=_preview_data_url(img),
        count=len(items),
        items=items,
    )


# ------------------------------------------------------------------ book API

@app.post("/api/books")
def api_create_book():
    raw = request.get_json(silent=True) or {}
    data, error = _clean_book_payload(raw)
    if error:
        return jsonify(error=error), 400
    _resolve_cover(data)

    conn = db.connect()
    try:
        book = db.add_book(conn, data)
    finally:
        conn.close()
    return jsonify(book=book), 201


@app.patch("/api/books/<int:book_id>")
def api_update_book(book_id: int):
    raw = request.get_json(silent=True) or {}
    data, error = _clean_book_payload(raw, partial=True)
    if error:
        return jsonify(error=error), 400
    _resolve_cover(data)

    conn = db.connect()
    try:
        if not db.get_book(conn, book_id):
            return jsonify(error="Книга не найдена"), 404
        book = db.update_book(conn, book_id, data)
    finally:
        conn.close()
    return jsonify(book=book)


@app.delete("/api/books/<int:book_id>")
def api_delete_book(book_id: int):
    conn = db.connect()
    try:
        book = db.delete_book(conn, book_id)
        left = conn.execute(
            "SELECT COUNT(*) AS n FROM books WHERE photo = ?",
            (book["photo"] if book else None,),
        ).fetchone()["n"] if book and book.get("photo") else 0
    finally:
        conn.close()

    if not book:
        return jsonify(error="Книга не найдена"), 404

    if book.get("photo") and left == 0 and PHOTO_RE.match(book["photo"]):
        try:
            (PHOTO_DIR / book["photo"]).unlink(missing_ok=True)
        except OSError:
            pass
    return jsonify(ok=True)


@app.post("/api/books/reorder")
def api_reorder_books():
    raw = request.get_json(silent=True) or {}
    ids = raw.get("ids")
    if not isinstance(ids, list) or not ids:
        return jsonify(error="Нужен список id книг"), 400
    try:
        ids = [int(x) for x in ids]
    except (TypeError, ValueError):
        return jsonify(error="Некорректный список id"), 400

    conn = db.connect()
    try:
        books = db.reorder_books(conn, ids)
    except ValueError as err:
        return jsonify(error=str(err)), 400
    finally:
        conn.close()
    return jsonify(books=books)


# ------------------------------------------------------------------- lookup

@app.get("/api/lookup")
def api_lookup():
    title = (request.args.get("title") or "").strip()
    author = (request.args.get("author") or "").strip()
    q = " ".join(part for part in (title, author) if part).strip()
    if len(q) < 2:
        return jsonify(error="Введите название книги"), 400

    params = {
        "q": q,
        "limit": "6",
        "fields": "title,author_name,first_publish_year,cover_i,isbn,subject,number_of_pages_median",
        "lang": "ru",
    }
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ShelfApp/1.0 (local library app)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:
        return jsonify(error="Не удалось получить данные из интернета"), 502

    items = []
    for doc in (payload.get("docs") or [])[:6]:
        cover_i = doc.get("cover_i")
        cover = f"https://covers.openlibrary.org/b/id/{cover_i}-M.jpg" if cover_i else None
        authors = doc.get("author_name") or []
        subjects = doc.get("subject") or []
        # pick a short genre-like subject
        genre = ""
        for s in subjects:
            if isinstance(s, str) and 3 <= len(s) <= 40:
                genre = s
                break
        items.append({
            "title": (doc.get("title") or "").strip(),
            "author": ", ".join(authors[:2]).strip(),
            "year": doc.get("first_publish_year"),
            "genre": genre,
            "cover": cover,
            "pages": doc.get("number_of_pages_median"),
        })
    return jsonify(items=items)


# ------------------------------------------------------------------- export

def _pack_rows(books: list[dict], width: int = 1040, row_h: int = 210) -> list[list[tuple[dict, int]]]:
    """Раскладывает книги по рядам полки для автономного каталога."""
    gap = 2
    reserve = 30
    rows: list[list[tuple[dict, int]]] = []
    current: list[tuple[dict, int]] = []
    used = 0
    for book in books:
        w = _spine_width(book.get("aspect") or 0.12, row_h)
        if current and used + w + gap + reserve > width:
            rows.append(current)
            current = []
            used = 0
        current.append((book, w))
        used += w + gap
    if current:
        rows.append(current)
    return rows


@app.get("/export")
def export_catalog():
    conn = db.connect()
    try:
        books = db.list_books(conn)
        stats = db.stats(conn)
    finally:
        conn.close()

    e = html.escape

    def photo_b64(book: dict) -> str:
        name = book.get("photo")
        if not name or not PHOTO_RE.match(name):
            return ""
        path = PHOTO_DIR / name
        if not path.exists():
            return ""
        return base64.b64encode(path.read_bytes()).decode("ascii")

    def cover_b64(book: dict) -> str:
        name = book.get("cover")
        if not name or not PHOTO_RE.match(name):
            return ""
        path = PHOTO_DIR / name
        if not path.exists():
            return ""
        return base64.b64encode(path.read_bytes()).decode("ascii")

    # --- полка
    shelf_rows = []
    for row in _pack_rows(books):
        spines = []
        for book, width in row:
            color = book["color"] if COLOR_RE.match(book["color"] or "") else "#6b5b4a"
            light, dark = _hex_shade(color, 0.18), _hex_shade(color, -0.25)
            spines.append(
                f'<div class="spine" style="width:{width}px;'
                f'background:linear-gradient(180deg,{light},{color} 62%,{dark});'
                f'color:{_ink_for(color)}"><span>{e(book["title"])}</span></div>'
            )
        shelf_rows.append(
            '<div class="shelf-row"><div class="books">'
            + "".join(spines)
            + '<div class="bookend"></div></div><div class="board"></div></div>'
        )

    # --- карточки книг
    cards = []
    status_label = {"read": "прочитано", "reading": "читаю", "unread": "не прочитано"}
    for book in books:
        b64 = photo_b64(book)
        c64 = cover_b64(book)
        strip = ""
        if c64:
            strip = f'<img class="strip cover" src="data:image/jpeg;base64,{c64}" alt="Обложка книги">'
        elif b64:
            strip = f'<img class="strip" src="data:image/jpeg;base64,{b64}" alt="Корешок книги">'
        meta = " · ".join(
            part for part in (
                e(book["genre"]) if book.get("genre") else "",
                str(book["year"]) if book.get("year") else "",
            ) if part
        )
        cards.append(f"""
        <article class="card">
          {strip}
          <h3>{e(book['title'])}</h3>
          <div class="author">{e(book['author'] or 'Автор не указан')}</div>
          <div class="meta">{meta or '&nbsp;'}</div>
          <div class="badges">
            <span class="badge">{status_label.get(book['status'], 'не прочитано')}</span>
            <span class="stars">{'★' * (book['rating'] or 0)}{'☆' * (5 - (book['rating'] or 0))}</span>
          </div>
          {f'<p class="note">{e(book["note"])}</p>' if book.get('note') else ''}
        </article>""")

    generated = datetime.now().strftime("%d.%m.%Y %H:%M")
    doc = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Моя полка — каталог книг</title>
<style>
  :root {{ --bg:#14110e; --panel:#1d1813; --panel2:#241d16; --ink:#efe6d8;
           --muted:#a99a86; --accent:#d9a441; --line:#33291f; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
          font:16px/1.55 -apple-system,'Segoe UI',Roboto,sans-serif; }}
  .wrap {{ max-width:1100px; margin:0 auto; padding:36px 22px 70px; }}
  h1 {{ font-family:Georgia,serif; font-size:36px; margin:0 0 4px; }}
  h2 {{ font-family:Georgia,serif; font-size:22px; margin:34px 0 14px; }}
  .muted {{ color:var(--muted); }}
  .stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(130px,1fr));
            gap:12px; margin:24px 0 8px; }}
  .stat {{ background:var(--panel); border:1px solid var(--line);
           border-radius:14px; padding:14px 16px; }}
  .stat b {{ display:block; font:600 27px/1.1 Georgia,serif; color:var(--accent); }}
  .stat span {{ font-size:11.5px; color:var(--muted); text-transform:uppercase;
                letter-spacing:.06em; }}
  .shelf {{ background:radial-gradient(120% 130% at 50% 0%, #2a2118, #17120d 70%);
            border:1px solid var(--line); border-radius:18px;
            padding:32px 26px 0; margin:20px 0 10px; }}
  .shelf-row {{ margin-bottom:26px; }}
  .books {{ display:flex; align-items:flex-end; gap:2px; }}
  .spine {{ height:210px; border-radius:3px 3px 0 0; display:flex;
            align-items:center; justify-content:center; overflow:hidden;
            box-shadow:inset -6px 0 10px rgba(0,0,0,.28), 0 8px 18px rgba(0,0,0,.35); }}
  .spine span {{ writing-mode:vertical-rl; rotate:180deg; font-size:11px;
                 letter-spacing:.3px; white-space:nowrap; overflow:hidden;
                 max-height:190px; padding:6px 0; }}
  .bookend {{ width:22px; height:70px; margin-left:6px; align-self:flex-end;
              background:linear-gradient(180deg,#6b5133,#2f2114);
              border-radius:3px 3px 0 0; }}
  .board {{ height:18px; background:linear-gradient(180deg,#7a5433,#3c2817);
            border-radius:4px; margin:0 -6px;
            box-shadow:0 14px 26px rgba(0,0,0,.5); }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(230px,1fr));
           gap:16px; }}
  .card {{ background:var(--panel); border:1px solid var(--line);
           border-radius:14px; padding:16px; overflow:hidden; }}
  .strip {{ display:block; width:100%; max-height:74px; object-fit:contain;
            background:#0f0c09; border-radius:6px; margin-bottom:12px; }}
  .strip.cover {{ max-height:180px; object-fit:cover; }}
  .card h3 {{ margin:0 0 4px; font-size:17px; font-family:Georgia,serif; }}
  .author {{ color:var(--muted); font-size:14px; }}
  .meta {{ color:var(--muted); font-size:13px; margin-top:2px; }}
  .badges {{ display:flex; align-items:center; justify-content:space-between;
             gap:8px; margin-top:10px; font-size:12.5px; }}
  .badge {{ border:1px solid var(--line); border-radius:999px; padding:2px 9px;
            color:var(--muted); }}
  .stars {{ color:var(--accent); letter-spacing:1px; }}
  .note {{ margin:10px 0 0; font-size:13.5px; color:#c9bca8; }}
  footer {{ margin-top:40px; font-size:13px; color:var(--muted); }}
  @media print {{ body {{ background:#fff; color:#111; }}
    .shelf {{ background:#f4efe6; }} .card,.stat {{ background:#fff; }} }}
</style></head>
<body><div class="wrap">
  <h1>Моя полка</h1>
  <div class="muted">Цифровой каталог домашней библиотеки · сформирован {generated}</div>

  <div class="stats">
    <div class="stat"><b>{stats['total']}</b><span>{_plural_word(stats['total'], 'книга', 'книги', 'книг')} всего</span></div>
    <div class="stat"><b>{stats['read']}</b><span>прочитано</span></div>
    <div class="stat"><b>{stats['reading']}</b><span>читаю</span></div>
    <div class="stat"><b>{stats['authors']}</b><span>{_plural_word(stats['authors'], 'автор', 'автора', 'авторов')}</span></div>
  </div>

  <h2>Полка</h2>
  <div class="shelf">
    {''.join(shelf_rows) or '<div class="muted" style="padding:30px 0">Полка пока пуста</div>'}
  </div>

  <h2>Книги</h2>
  <div class="grid">
    {''.join(cards) or '<div class="muted">Книги ещё не добавлены</div>'}
  </div>

  <footer>Сгенерировано приложением «Полка» — цифровой двойник книжной полки.
  Файл автономный: открывается без интернета и без сервера.</footer>
</div></body></html>"""

    return Response(
        doc,
        mimetype="text/html",
        headers={"Content-Disposition": 'attachment; filename="polka-catalog.html"'},
    )


# ------------------------------------------------------------------- PWA

@app.get("/sw.js")
def service_worker():
    return app.send_static_file("sw.js"), 200, {"Content-Type": "application/javascript", "Service-Worker-Allowed": "/"}


# ------------------------------------------------------------------- errors

@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


@app.errorhandler(413)
def too_large(_):
    if request.path.startswith("/api/"):
        return jsonify(error="Фото слишком большое (максимум 30 МБ)"), 413
    flash("Фото слишком большое (максимум 30 МБ)", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
