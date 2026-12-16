"""OCR текста на корешке книги.

Использует системную библиотеку libtesseract через ctypes — без тяжёлых
зависимостей и без внешних сервисов. Если библиотеки или языковых данных нет,
функции возвращают пустой результат, и приложение работает без OCR.

Языковые данные: data/tessdata/rus.traineddata + eng.traineddata.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import re
import threading
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
TESSDATA_DIR = BASE_DIR / "data" / "tessdata"

_lib = None
_ocr_lock = threading.Lock()

_LETTERS_RE = re.compile(r"[A-Za-zА-Яа-яЁё]")
_SPACES_RE = re.compile(r"\s+")
_JUNK_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё .,:;!?'\"()«»\-—/]")


def _load_lib():
    """Загружает libtesseract и настраивает сигнатуры C-функций."""
    global _lib
    if _lib is not None:
        return _lib

    candidates = []
    found = ctypes.util.find_library("tesseract")
    if found:
        candidates.append(found)
    candidates += ["libtesseract.so.5.5", "libtesseract.so.5", "libtesseract.so"]

    lib = None
    for name in candidates:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        return None

    lib.TessBaseAPICreate.restype = ctypes.c_void_p
    lib.TessBaseAPICreate.argtypes = []

    lib.TessBaseAPIInit3.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.TessBaseAPIInit3.restype = ctypes.c_int

    lib.TessBaseAPISetVariable.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.TessBaseAPISetVariable.restype = ctypes.c_int

    lib.TessBaseAPISetImage.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ]
    lib.TessBaseAPISetImage.restype = None

    lib.TessBaseAPIGetUTF8Text.argtypes = [ctypes.c_void_p]
    lib.TessBaseAPIGetUTF8Text.restype = ctypes.c_void_p

    lib.TessBaseAPIMeanTextConf.argtypes = [ctypes.c_void_p]
    lib.TessBaseAPIMeanTextConf.restype = ctypes.c_int

    lib.TessDeleteText.argtypes = [ctypes.c_void_p]
    lib.TessDeleteText.restype = None

    lib.TessBaseAPIDelete.argtypes = [ctypes.c_void_p]
    lib.TessBaseAPIDelete.restype = None

    _lib = lib
    return lib


def available() -> bool:
    """Есть ли библиотека и русские языковые данные."""
    if not (TESSDATA_DIR / "rus.traineddata").exists():
        return False
    return _load_lib() is not None


def _score(text: str) -> int:
    letters = len(_LETTERS_RE.findall(text))
    digits = sum(ch.isdigit() for ch in text)
    junk = sum(1 for ch in text if not (ch.isalnum() or ch in " .,-—:;!?'\"()«»/"))
    return letters * 2 + digits - junk * 2


def clean_text(text: str) -> str:
    """Убирает мусор OCR, оставляя читаемую строку."""
    text = text.replace("\n", " ").replace("\r", " ")
    text = _JUNK_RE.sub(" ", text)
    text = _SPACES_RE.sub(" ", text)
    return text.strip(" .,:;-—/|")


def _ocr_gray(gray: np.ndarray, psm: str = "7") -> tuple[str, int]:
    """Возвращает (текст, средняя уверенность Tesseract 0..100)."""
    lib = _load_lib()
    if lib is None or gray.ndim != 2 or gray.size == 0:
        return "", 0

    gray = np.ascontiguousarray(gray)
    with _ocr_lock:
        handle = lib.TessBaseAPICreate()
        if not handle:
            return "", 0
        try:
            if lib.TessBaseAPIInit3(handle, str(TESSDATA_DIR).encode(), b"rus+eng") != 0:
                return "", 0
            lib.TessBaseAPISetVariable(handle, b"tessedit_pageseg_mode", psm.encode())
            lib.TessBaseAPISetImage(
                handle,
                gray.ctypes.data_as(ctypes.c_void_p),
                int(gray.shape[1]),
                int(gray.shape[0]),
                1,
                int(gray.strides[0]),
            )
            ptr = lib.TessBaseAPIGetUTF8Text(handle)
            if not ptr:
                return "", 0
            try:
                text = ctypes.string_at(ptr).decode("utf-8", "ignore")
                confidence = int(lib.TessBaseAPIMeanTextConf(handle))
            finally:
                lib.TessDeleteText(ptr)
            return text, max(0, min(100, confidence))
        finally:
            lib.TessBaseAPIDelete(handle)


def _variant_images(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Увеличивает корешок и готовит три контрастных варианта."""
    h, w = gray.shape[:2]
    scale = min(6.0, max(1.0, 150.0 / max(h, 1)))
    if scale > 1.05:
        gray = cv2.resize(
            gray, (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_CUBIC,
        )

    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(gray)
    blur = cv2.GaussianBlur(clahe, (3, 3), 0)

    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if float(otsu.mean()) < 127.0:
        otsu = cv2.bitwise_not(otsu)

    adaptive = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY, 31, 9,
    )
    return clahe, otsu, adaptive


def _rotations(gray: np.ndarray):
    """Корешок бывает вертикальным и горизонтальным — перебираем разумные повороты."""
    h, w = gray.shape[:2]
    if h >= w:
        return [
            (90, cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)),
            (270, cv2.rotate(gray, cv2.ROTATE_90_COUNTERCLOCKWISE)),
        ]
    return [
        (0, gray),
        (180, cv2.rotate(gray, cv2.ROTATE_180)),
    ]


def _jpeg_smooth(img: np.ndarray, quality: int = 95) -> np.ndarray:
    """Лёгкое JPEG-сглаживание: убирает шум сенсора, помогает мелкому тексту."""
    ok, buffer = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return img
    decoded = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    return decoded if decoded is not None else img


def _try_source(gray: np.ndarray, best: dict, psm: str = "7") -> dict:
    """Прогоняет один вариант изображения через все повороты и пороги."""
    best_rank = (best["confidence"], len(_LETTERS_RE.findall(best["text"])))

    for rotation, rotated in _rotations(gray):
        if min(rotated.shape[:2]) < 12:
            continue
        for variant in _variant_images(rotated)[:2]:
            if variant.shape[1] < 40 or variant.shape[0] < 12:
                continue
            raw, confidence = _ocr_gray(variant, psm)
            text = clean_text(raw)
            letters = len(_LETTERS_RE.findall(text))
            digits = sum(ch.isdigit() for ch in text)
            if letters < 2 and digits < 2:
                continue
            rank = (confidence, letters)
            if rank > best_rank:
                best_rank = rank
                best = {
                    "text": text,
                    "score": _score(text),
                    "confidence": confidence,
                    "rotation": rotation,
                }
    return best


def read_spine(crop: np.ndarray) -> dict:
    """Распознаёт текст на вырезанном корешке.

    Возвращает {"text", "score", "confidence", "rotation"}; rotation — на сколько
    градусов повернуть исходный корешок, чтобы текст стал горизонтальным.
    Основной критерий выбора — уверенность Tesseract, а не длина строки:
    длинный мусор часто «увереннее» короткого правильного ответа.
    """
    empty = {"text": "", "score": 0, "confidence": 0, "rotation": 0}
    if crop is None or crop.size == 0 or not available():
        return empty

    if crop.ndim == 3:
        smoothed = _jpeg_smooth(crop)
        sources = [
            cv2.cvtColor(smoothed, cv2.COLOR_BGR2GRAY),
            cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY),
        ]
    else:
        sources = [_jpeg_smooth(crop)[:, :, 0], crop]

    best = empty
    for gray in sources:
        best = _try_source(gray, best)

    # если уверенность низкая — пробуем адаптивный порог и режим блока текста
    if best["confidence"] < 45:
        for rotation, rotated in _rotations(sources[0]):
            variants = _variant_images(rotated)
            for variant in (variants[1], variants[2]):
                if variant.shape[1] < 40 or variant.shape[0] < 12:
                    continue
                raw, confidence = _ocr_gray(variant, "6")
                text = clean_text(raw)
                letters = len(_LETTERS_RE.findall(text))
                if letters < 2:
                    continue
                rank = (confidence, letters)
                if rank > (best["confidence"], len(_LETTERS_RE.findall(best["text"]))):
                    best = {
                        "text": text,
                        "score": _score(text),
                        "confidence": confidence,
                        "rotation": rotation,
                    }

    if best["confidence"] < 38:
        return empty
    return best


def read_text(crop: np.ndarray) -> str:
    return read_spine(crop)["text"]
