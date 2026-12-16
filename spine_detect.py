"""Поиск книжных корешков на фотографии полки.

Подход: проекционный анализ.
1) Горизонтальные линии (полки) делят фото на ряды книг.
2) Внутри каждого ряда вертикальные границы (корешки) ищутся по профилю
   горизонтального градиента: линии стыков книг дают устойчивый пик.
3) Для каждого корешка берётся медианный цвет из центральной области.

Возвращаем координаты как доли от ширины/высоты изображения (0..1),
чтобы фронтенд мог рисовать рамки поверх фото при любом размере экрана.
"""

from __future__ import annotations

import cv2
import numpy as np

MAX_WIDTH = 1600
MIN_STRIP_W = 0.006      # минимальная ширина корешка, доля ширины кадра
MAX_STRIP_W = 0.22       # максимальная ширина (шире — это уже не корешок)
MIN_ROW_H = 0.08         # минимальная высота ряда, доля высоты кадра
BORDER_THRESHOLD = 0.24  # порог пика профиля границ
MIN_EDGE_PX = 10         # минимальное расстояние между границами, px


def _find_rows(gray: np.ndarray, w: int, h: int) -> list[tuple[int, int]]:
    """Ряды книг между горизонтальными линиями полок."""
    sob = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    peak = float(sob.max()) if sob.size else 0.0
    if peak <= 1e-6:
        return [(0, h)]

    binary = (sob > max(30.0, peak * 0.25)).astype(np.uint8)
    counts = binary.sum(axis=1)
    thr = w * 0.55  # линия полки должна пересекать большую часть кадра
    ys = np.where(counts >= thr)[0]

    if len(ys) == 0:
        return [(0, h)]

    groups: list[tuple[int, int]] = []
    start = prev = int(ys[0])
    for y in ys[1:]:
        y = int(y)
        if y - prev <= 4:
            prev = y
        else:
            groups.append((start, prev))
            start = prev = y
    groups.append((start, prev))

    centers = [(a + b) // 2 for a, b in groups]
    bounds = [0] + centers + [h]
    bands: list[tuple[int, int]] = []
    for i in range(len(bounds) - 1):
        top = bounds[i] + (10 if i > 0 else 0)
        bot = bounds[i + 1] - (10 if i < len(bounds) - 2 else 0)
        if bot - top > h * MIN_ROW_H:
            bands.append((top, bot))

    return bands or [(0, h)]


def _find_borders(band_gray: np.ndarray, w: int) -> list[int]:
    """Вертикальные границы корешков внутри ряда."""
    sob = np.abs(cv2.Sobel(band_gray, cv2.CV_32F, 1, 0, ksize=3))
    col = sob.mean(axis=0)
    col = cv2.GaussianBlur(col.reshape(1, -1), (9, 1), 0).ravel()

    peak = float(col.max()) if col.size else 0.0
    if peak <= 1e-6:
        return [0, w]

    norm = col / peak
    borders = [0]
    min_dist = max(MIN_EDGE_PX, int(w * 0.008))
    i = 1
    while i < w - 1:
        if norm[i] >= BORDER_THRESHOLD and norm[i] >= norm[i - 1] and norm[i] >= norm[i + 1]:
            if i - borders[-1] >= min_dist:
                borders.append(i)
            elif norm[i] > norm[borders[-1]]:
                borders[-1] = i
            i += 1
        else:
            i += 1
    borders.append(w)
    return borders


def _median_color(bgr: np.ndarray) -> str:
    """Медианный цвет области в виде #rrggbb (устойчив к бликам и теням)."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    s = hsv[:, :, 1]
    mask = ~((v > 245) & (s < 25))  # выкидываем блики
    pixels = bgr[mask] if mask.any() else bgr.reshape(-1, 3)
    if pixels.size == 0:
        pixels = bgr.reshape(-1, 3)
    b, g, r = np.median(pixels, axis=0).astype(int)
    return f"#{r:02x}{g:02x}{b:02x}"


def _refine_top(gray: np.ndarray, x1: int, x2: int, top: int, bot: int) -> int:
    """Уточняет верхнюю границу книги по первому сильному горизонтальному краю.

    Нужен для фото, где ряд книг не отделён линией полки (наклон, общий план):
    иначе рамка захватывает пустую стену над книгами.
    """
    band = gray[top:bot, x1:x2]
    if band.ndim != 2 or band.shape[0] < 10 or band.shape[1] < 4:
        return top

    sob = np.abs(cv2.Sobel(band, cv2.CV_32F, 0, 1, ksize=3))
    prof = sob.mean(axis=1)
    prof = cv2.GaussianBlur(prof.reshape(-1, 1), (1, 9), 0).ravel()

    limit = max(3, int(prof.size * 0.45))
    head = prof[:limit]
    peak = float(head.max())
    if peak < 8.0:
        return top

    threshold = peak * 0.45
    first = int(np.argmax(head >= threshold))
    if first <= 1:
        return top
    return top + first


def detect_spines(path: str) -> dict:
    img = cv2.imread(path)
    if img is None:
        return {"spines": [], "img_w": 0, "img_h": 0, "rows": 0}

    h0, w0 = img.shape[:2]
    scale = min(1.0, MAX_WIDTH / float(w0))
    if scale < 1.0:
        img = cv2.resize(img, (int(w0 * scale), int(h0 * scale)), interpolation=cv2.INTER_AREA)

    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)

    spines: list[dict] = []
    rows = _find_rows(gray, w, h)

    for top, bot in rows:
        band = gray[top:bot, :]
        band_h = bot - top
        if band_h < 20:
            continue

        borders = _find_borders(band, w)
        for x1, x2 in zip(borders, borders[1:]):
            width = x2 - x1
            if width < max(8, int(w * MIN_STRIP_W)) or width > w * MAX_STRIP_W:
                continue

            y1 = _refine_top(gray, x1, x2, top, bot)
            y2 = bot
            strip_h = y2 - y1
            if strip_h < 20:
                continue

            pad_x = max(2, int(width * 0.12))
            pad_y = max(2, int(strip_h * 0.06))
            patch = img[y1 + pad_y:y2 - pad_y, x1 + pad_x:x2 - pad_x]
            if patch.size == 0:
                continue

            # отсев пустых/однородных областей (стена, тень)
            patch_gray = gray[y1 + pad_y:y2 - pad_y, x1 + pad_x:x2 - pad_x]
            if patch_gray.size and float(patch_gray.std()) < 4.0:
                continue

            spines.append({
                "x": round(x1 / w, 5),
                "y": round(y1 / h, 5),
                "w": round(width / w, 5),
                "h": round(strip_h / h, 5),
                "color": _median_color(patch),
            })

    spines.sort(key=lambda s: (s["y"], s["x"]))
    return {"spines": spines, "img_w": w, "img_h": h, "rows": len(rows)}
