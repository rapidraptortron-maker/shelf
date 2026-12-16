"""«Полка» — цифровой двойник книжной полки.

Загружаешь фото полки → приложение находит корешки (OpenCV), вытаскивает их
цвета → книги появляются на интерактивной 2D-полке в браузере.

Запуск:  .venv/bin/python app.py   →  http://127.0.0.1:5000
"""

from __future__ import annotations

import base64
import html
import re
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
from spine_detect import detect_spines

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "static" / "uploads"
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD = 30 * 1024 * 1024
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.secret_key = "shelf-local-dev-key"

db.init_db()


# ----------------------------------------------------------------- helpers

def _get_shelf_or_404(shelf_id: int) -> dict:
    conn = db.connect()
    try:
        shelf = db.get_shelf(conn, shelf_id)
    finally:
        conn.close()
    if not shelf:
        abort(404)
    return shelf


def _clamp01(value) -> float | None:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return None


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

    if "author" in raw:
        data["author"] = text("author", 200) or None
    if "genre" in raw:
        data["genre"] = text("genre", 100) or None
    if "note" in raw:
        data["note"] = text("note", 2000) or None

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

    for key in ("x", "y", "w", "h"):
        if key in raw:
            data[key] = _clamp01(raw.get(key))

    return data, None


def _save_photo(file_storage) -> tuple[str, int, int]:
    """Сохраняет загруженное фото (JPEG, до 2200 px) и возвращает имя + размеры."""
    ext = Path(file_storage.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("Поддерживаются изображения JPG, PNG или WebP")

    raw = file_storage.read()
    if not raw:
        raise ValueError("Файл пустой")

    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Не удалось прочитать изображение. Попробуй другой файл.")

    h, w = img.shape[:2]
    max_side = 2200
    scale = min(1.0, max_side / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.jpg"
    ok = cv2.imwrite(str(UPLOAD_DIR / filename), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ValueError("Не удалось сохранить фото на диск")
    return filename, w, h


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


def _plural_word(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not (12 <= n100 <= 14):
        return few
    return many


# ------------------------------------------------------------------- pages

@app.route("/")
def index():
    conn = db.connect()
    try:
        shelves = db.list_shelves(conn)
    finally:
        conn.close()
    return render_template("index.html", shelves=shelves)


@app.post("/shelves")
def create_shelf():
    name = (request.form.get("name") or "").strip()[:120] or "Моя полка"
    upload = request.files.get("photo")
    if upload is None or not upload.filename:
        flash("Выбери фото полки", "error")
        return redirect(url_for("index"))

    try:
        filename, img_w, img_h = _save_photo(upload)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))

    photo_path = UPLOAD_DIR / filename
    result = detect_spines(str(photo_path))

    conn = db.connect()
    try:
        shelf_id = db.create_shelf(conn, name, filename, img_w, img_h)
        db.replace_candidates(conn, shelf_id, result["spines"])
    finally:
        conn.close()

    return redirect(url_for("shelf_page", shelf_id=shelf_id))


@app.get("/shelves/<int:shelf_id>")
def shelf_page(shelf_id: int):
    conn = db.connect()
    try:
        shelf = db.get_shelf(conn, shelf_id)
        if not shelf:
            abort(404)
        books = db.books_for_shelf(conn, shelf_id)
        candidates = db.list_candidates(conn, shelf_id)
        stats = db.stats_for_shelf(conn, shelf_id)
    finally:
        conn.close()
    return render_template(
        "shelf.html",
        shelf=shelf,
        books=books,
        candidates=candidates,
        stats=stats,
    )


# --------------------------------------------------------------- shelf API

@app.delete("/api/shelves/<int:shelf_id>")
def api_delete_shelf(shelf_id: int):
    conn = db.connect()
    try:
        shelf = db.get_shelf(conn, shelf_id)
        if not shelf:
            return jsonify(error="Полка не найдена"), 404
        db.delete_shelf(conn, shelf_id)
    finally:
        conn.close()

    photo = UPLOAD_DIR / shelf["photo"]
    try:
        photo.unlink(missing_ok=True)
    except OSError:
        pass
    return jsonify(ok=True)


@app.post("/api/shelves/<int:shelf_id>/detect")
def api_redetect(shelf_id: int):
    conn = db.connect()
    try:
        shelf = db.get_shelf(conn, shelf_id)
        if not shelf:
            return jsonify(error="Полка не найдена"), 404
    finally:
        conn.close()

    result = detect_spines(str(UPLOAD_DIR / shelf["photo"]))

    conn = db.connect()
    try:
        db.replace_candidates(conn, shelf_id, result["spines"])
        candidates = db.list_candidates(conn, shelf_id)
    finally:
        conn.close()

    return jsonify(ok=True, count=len(candidates), candidates=candidates)


# ---------------------------------------------------------------- book API

@app.get("/api/shelves/<int:shelf_id>/books")
def api_list_books(shelf_id: int):
    conn = db.connect()
    try:
        if not db.get_shelf(conn, shelf_id):
            return jsonify(error="Полка не найдена"), 404
        books = db.books_for_shelf(conn, shelf_id)
    finally:
        conn.close()
    return jsonify(books=books)


@app.post("/api/shelves/<int:shelf_id>/books")
def api_create_book(shelf_id: int):
    raw = request.get_json(silent=True) or {}
    data, error = _clean_book_payload(raw)
    if error:
        return jsonify(error=error), 400

    candidate_id = raw.get("candidate_id")
    candidate_id = candidate_id if isinstance(candidate_id, int) else None

    conn = db.connect()
    try:
        if not db.get_shelf(conn, shelf_id):
            return jsonify(error="Полка не найдена"), 404
        book_id = db.add_book(conn, shelf_id, data)
        if candidate_id:
            db.use_candidate(conn, shelf_id, candidate_id)
        book = db.get_book(conn, book_id)
    finally:
        conn.close()
    return jsonify(book=book), 201


@app.patch("/api/books/<int:book_id>")
def api_update_book(book_id: int):
    raw = request.get_json(silent=True) or {}
    data, error = _clean_book_payload(raw, partial=True)
    if error:
        return jsonify(error=error), 400

    conn = db.connect()
    try:
        if not db.get_book(conn, book_id):
            return jsonify(error="Книга не найдена"), 404
        db.update_book(conn, book_id, data)
        book = db.get_book(conn, book_id)
    finally:
        conn.close()
    return jsonify(book=book)


@app.delete("/api/books/<int:book_id>")
def api_delete_book(book_id: int):
    conn = db.connect()
    try:
        ok = db.delete_book(conn, book_id)
    finally:
        conn.close()
    if not ok:
        return jsonify(error="Книга не найдена"), 404
    return jsonify(ok=True)


# ----------------------------------------------------------------- export

@app.get("/shelves/<int:shelf_id>/export")
def export_shelf(shelf_id: int):
    conn = db.connect()
    try:
        shelf = db.get_shelf(conn, shelf_id)
        if not shelf:
            abort(404)
        books = db.books_for_shelf(conn, shelf_id)
        stats = db.stats_for_shelf(conn, shelf_id)
    finally:
        conn.close()

    photo_path = UPLOAD_DIR / shelf["photo"]
    photo_b64 = base64.b64encode(photo_path.read_bytes()).decode("ascii") if photo_path.exists() else ""

    e = html.escape
    spines_html = []
    for book in books:
        color = book["color"] if COLOR_RE.match(book["color"] or "") else "#6b5b4a"
        width = max(26, min(88, int((book["w"] or 0.045) * 1100)))
        light = _hex_shade(color, 0.18)
        dark = _hex_shade(color, -0.25)
        ink = "#f6efe2" if _luminance(color) < 0.55 else "#2a2017"
        spines_html.append(
            f'<div class="spine" style="width:{width}px;'
            f'background:linear-gradient(180deg,{light},{color} 62%,{dark});color:{ink}">'
            f'<span>{e(book["title"])}</span></div>'
        )

    rows = "".join(
        "<tr>"
        f"<td>{i}</td>"
        f'<td><span class="dot" style="background:{e(b["color"] or "#6b5b4a")}"></span>{e(b["title"])}</td>'
        f"<td>{e(b['author'] or '—')}</td>"
        f"<td>{e(b['genre'] or '—')}</td>"
        f"<td>{e(str(b['year']) if b['year'] else '—')}</td>"
        f"<td>{ {'read': 'прочитано', 'reading': 'читаю'}.get(b['status'], 'не прочитано') }</td>"
        f"<td>{'★' * (b['rating'] or 0) or '—'}</td>"
        f"<td>{e(b['note'] or '')}</td>"
        "</tr>"
        for i, b in enumerate(books, 1)
    )

    generated = datetime.now().strftime("%d.%m.%Y %H:%M")
    doc = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(shelf['name'])} — каталог полки</title>
<style>
  :root {{ --bg:#14110e; --panel:#1d1813; --ink:#efe6d8; --muted:#a99a86; --accent:#d9a441; --line:#2e2720; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink); font:16px/1.55 -apple-system,'Segoe UI',Roboto,sans-serif; }}
  .wrap {{ max-width:1100px; margin:0 auto; padding:36px 22px 70px; }}
  h1 {{ font-family:Georgia,serif; font-size:34px; margin:0 0 6px; }}
  .muted {{ color:var(--muted); }}
  .stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(130px,1fr)); gap:12px; margin:26px 0; }}
  .stat {{ background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:14px 16px; }}
  .stat b {{ display:block; font-size:26px; color:var(--accent); }}
  .shelf {{ background:radial-gradient(120% 130% at 50% 0%, #2a2118, #17120d 70%);
            border:1px solid var(--line); border-radius:18px; padding:34px 26px 0; margin:20px 0 30px; }}
  .spines {{ display:flex; align-items:flex-end; gap:2px; min-height:220px; padding:0 8px; }}
  .spine {{ height:220px; border-radius:3px 3px 0 0; display:flex; align-items:center; justify-content:center;
            box-shadow:inset -6px 0 10px rgba(0,0,0,.28), 0 8px 18px rgba(0,0,0,.35); overflow:hidden; }}
  .spine span {{ writing-mode:vertical-rl; rotate:180deg; font-size:11px; letter-spacing:.4px;
                 white-space:nowrap; overflow:hidden; max-height:190px; padding:6px 0; }}
  .board {{ height:18px; background:linear-gradient(#7a5433,#3c2817); border-radius:4px; margin:0 -8px;
            box-shadow:0 14px 26px rgba(0,0,0,.5); }}
  table {{ width:100%; border-collapse:collapse; background:var(--panel); border-radius:14px; overflow:hidden; }}
  th, td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--line); vertical-align:top; }}
  th {{ background:#241d16; font-size:13px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); }}
  tr:last-child td {{ border-bottom:none; }}
  .dot {{ display:inline-block; width:11px; height:11px; border-radius:3px; margin-right:8px; vertical-align:middle; }}
  img.photo {{ max-width:100%; border-radius:14px; border:1px solid var(--line); }}
  footer {{ margin-top:34px; font-size:14px; color:var(--muted); }}
  @media print {{ body {{ background:#fff; color:#111; }} .shelf {{ background:#f4efe6; }} }}
</style></head>
<body><div class="wrap">
  <h1>{e(shelf['name'])}</h1>
  <div class="muted">Цифровой каталог полки · сформирован {generated}</div>
  <div class="stats">
    <div class="stat"><b>{stats['total']}</b>{_plural_word(stats['total'], 'книга всего', 'книги всего', 'книг всего')}</div>
    <div class="stat"><b>{stats['read']}</b>прочитано</div>
    <div class="stat"><b>{stats['reading']}</b>читаю</div>
    <div class="stat"><b>{stats['authors']}</b>{_plural_word(stats['authors'], 'автор', 'автора', 'авторов')}</div>
  </div>
  <div class="shelf"><div class="spines">{''.join(spines_html) or '<span class="muted">Полка пока пуста</span>'}</div><div class="board"></div></div>
  <table>
    <thead><tr><th>#</th><th>Название</th><th>Автор</th><th>Жанр</th><th>Год</th><th>Статус</th><th>Оценка</th><th>Заметка</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="8" class="muted">Книги ещё не добавлены</td></tr>'}</tbody>
  </table>
  {'<h2 style="font-family:Georgia,serif;margin-top:34px">Исходное фото</h2><img class="photo" src="data:image/jpeg;base64,' + photo_b64 + '" alt="Фото полки">' if photo_b64 else ''}
  <footer>Сгенерировано приложением «Полка» — цифровой двойник книжной полки.</footer>
</div></body></html>"""

    return Response(
        doc,
        mimetype="text/html",
        headers={"Content-Disposition": f'attachment; filename="shelf-{shelf_id}-catalog.html"'},
    )


# ------------------------------------------------------------------ errors

@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


@app.errorhandler(413)
def too_large(_):
    flash("Фото слишком большое (максимум 30 МБ)", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
