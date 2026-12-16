"""Поиск корешка книги на фото.

Пользователь фотографирует одну книгу — вертикально или горизонтально.
Корешок — вытянутая полоса насыщенного цвета, поэтому:

1. перебираем пороги насыщенности и ищем связные цветные области;
2. выбираем область, похожую на корешок: вытянутую и плотно заполняющую
   свой прямоугольник (aspect ≥ 2.2, заполнение ≥ 0.33);
3. уточняем границы по доминирующему оттенку, чтобы отрезать фон,
   руку и одежду.

Возвращает прямоугольник в пикселях исходного изображения или None.
"""

from __future__ import annotations

import cv2
import numpy as np

MAX_SIDE = 1400
SAT_THRESHOLDS = (60, 75, 90, 105, 120, 135)


def _dominant_hue(hue: np.ndarray, mask: np.ndarray) -> int | None:
    """Самый частый оттенок в маске (с круговым сглаживанием)."""
    values = hue[mask]
    if values.size < 40:
        return None
    hist = np.bincount(values, minlength=180).astype(np.float32)
    kernel = np.array([1, 2, 3, 2, 1], dtype=np.float32)
    kernel /= kernel.sum()
    padded = np.concatenate([hist[-2:], hist, hist[:2]])
    smooth = np.convolve(padded, kernel, mode="same")[2:-2]
    return int(smooth.argmax())


def _hue_filter(hue: np.ndarray, mask: np.ndarray, peak: int, tol: int = 22) -> np.ndarray:
    diff = np.abs(hue.astype(np.int16) - peak)
    diff = np.minimum(diff, 180 - diff)
    return mask & (diff <= tol)


def _components(mask: np.ndarray):
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    return count, labels, stats


def _candidate_boxes(img: np.ndarray):
    """Список кандидатов-корешков: (score, box, component_mask)."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    min_area = 0.004 * w * h
    max_area = 0.85 * w * h

    found = []
    for threshold in SAT_THRESHOLDS:
        mask = ((sat > threshold) & (val > 35)).astype(np.uint8)
        count, labels, stats = _components(mask)
        for i in range(1, count):
            x, y, bw, bh, area = stats[i]
            if area < min_area or area > max_area:
                continue
            long_side, short_side = max(bw, bh), max(1, min(bw, bh))
            aspect = long_side / short_side
            if aspect < 1.8:
                continue
            fill = area / float(bw * bh)
            if fill < 0.30:
                continue
            score = area * (aspect ** 0.4) * (fill ** 1.5)
            found.append((score, (x, y, x + bw, y + bh), (labels == i)))

    # de-duplicate overlapping boxes (keep higher score)
    found.sort(key=lambda t: t[0], reverse=True)
    picked = []
    for score, box, comp in found:
        x1, y1, x2, y2 = box
        area = max(1, (x2 - x1) * (y2 - y1))
        overlap = False
        for _, pbox, _ in picked:
            px1, py1, px2, py2 = pbox
            ix1, iy1 = max(x1, px1), max(y1, py1)
            ix2, iy2 = min(x2, px2), min(y2, py2)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            parea = max(1, (px2 - px1) * (py2 - py1))
            if inter / float(min(area, parea)) > 0.45:
                overlap = True
                break
        if not overlap:
            picked.append((score, box, comp))
    return picked, hsv


def _pick_region(img: np.ndarray):
    """Лучшая «книжная» область: порог насыщенности, метка, score."""
    picked, hsv = _candidate_boxes(img)
    if not picked:
        return None, hsv
    score, box, comp = picked[0]
    # reconstruct a fake "best" compatible with old code path
    # but easier to just return the component mask info
    return (score, box, comp), hsv


def _refine_box(component: np.ndarray, hsv: np.ndarray) -> tuple[int, int, int, int] | None:
    peak = _dominant_hue(hsv[:, :, 0], component)
    refined = component
    if peak is not None:
        filtered = _hue_filter(hsv[:, :, 0], component, peak)
        if filtered.sum() > component.sum() * 0.25:
            refined = filtered
    ys, xs = np.where(refined)
    if xs.size < 50:
        return None
    x1, y1 = int(xs.min()), int(ys.min())
    x2, y2 = int(xs.max()) + 1, int(ys.max()) + 1
    return x1, y1, x2, y2


def find_spine(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """Прямоугольник корешка (x1, y1, x2, y2) на исходном фото."""
    boxes = find_spines(img)
    return boxes[0] if boxes else None


def find_spines(img: np.ndarray, max_count: int = 12) -> list[tuple[int, int, int, int]]:
    """Несколько корешков на одном фото (x1,y1,x2,y2 в пикселях исходника)."""
    if img is None or img.size == 0:
        return []

    h, w = img.shape[:2]
    scale = min(1.0, MAX_SIDE / float(max(h, w)))
    work = img
    if scale < 1.0:
        work = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    picked, hsv = _candidate_boxes(work)
    if not picked:
        return []

    inv = 1.0 / scale
    boxes = []
    for _score, _box, comp in picked:
        refined = _refine_box(comp, hsv)
        if refined is None:
            continue
        x1, y1, x2, y2 = refined
        boxes.append((
            int(round(x1 * inv)), int(round(y1 * inv)),
            int(round(x2 * inv)), int(round(y2 * inv)),
        ))
        if len(boxes) >= max_count:
            break

    # sort by reading order (top-to-bottom then left-to-right)
    boxes.sort(key=lambda b: (b[1] // max(1, h // 10), b[0]))
    return boxes


def crop_spine(img: np.ndarray, pad: float = 0.0) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Вырезает корешок. Если найти не удалось — возвращает всё фото.

    Запас по краям не добавляем: лишний фон (рука, стол) мешает OCR.
    """
    h, w = img.shape[:2]
    box = find_spine(img)
    if box is None:
        return img, (0, 0, w, h)

    x1, y1, x2, y2 = box
    if (x2 - x1) >= (y2 - y1):
        dx = int((x2 - x1) * pad)
        dy = 0
    else:
        dx = 0
        dy = int((y2 - y1) * pad)
    x1, y1 = max(0, x1 - dx), max(0, y1 - dy)
    x2, y2 = min(w, x2 + dx), min(h, y2 + dy)
    return img[y1:y2, x1:x2], (x1, y1, x2, y2)
