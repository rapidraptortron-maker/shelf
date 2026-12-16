"""OCR текста на корешке книги.

Использует системную библиотеку libtesseract через ctypes — без тяжёлых
зависимостей и без внешних сервисов. Если библиотеки или языковых данных нет,
функции возвращают пустой результат, и приложение работает без OCR.

Проверка слов — через libhunspell и словарь ru_RU (data/hunspell/):
1. из нескольких вариантов предобработки выбирается тот, где больше слов
   есть в словаре, — так «ДИТВНИК» проигрывает варианту «ДНЕВНИК»;
2. слово, которого нет в словаре, но которое отличается на одну букву от
   частого слова, исправляется («КНЙГА» → «КНИГА»). Имена собственные при
   этом не трогаются: они не похожи на частые слова.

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

import spell

BASE_DIR = Path(__file__).resolve().parent
TESSDATA_DIR = BASE_DIR / "data" / "tessdata"
WORDS_PATH = BASE_DIR / "data" / "ru_words.txt"

_lib = None
_ocr_lock = threading.Lock()
_words: dict[str, int] | None = None
_words_lock = threading.Lock()

_LETTERS_RE = re.compile(r"[A-Za-zА-Яа-яЁё]")
_WORD_RE = re.compile(r"[А-Яа-яЁё]+")
_SPACES_RE = re.compile(r"\s+")
_JUNK_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё .,:;!?'\"()«»\-—/]")

_RU_LETTERS = "абвгдежзийклмнопрстуфхцчшщъыьэюя"
MIN_WORD_LEN = 5
MIN_CANDIDATE_FREQ = 2000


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


def _load_words() -> dict[str, int]:
    """Частотный словарь русских слов: слово → частота.

    Файл data/ru_words.txt необязателен: без него исправление слов просто
    не работает, а OCR продолжает распознавать текст как раньше.
    """
    global _words
    if _words is not None:
        return _words

    with _words_lock:
        if _words is not None:
            return _words

        words: dict[str, int] = {}
        try:
            with open(WORDS_PATH, encoding="utf-8") as fh:
                for line in fh:
                    word, _, count = line.strip().partition(" ")
                    if not word or not count:
                        continue
                    try:
                        freq = int(count)
                    except ValueError:
                        continue
                    word = word.replace("ё", "е")
                    if word not in words:
                        words[word] = freq
        except OSError:
            words = {}

        _words = words
    return _words


def _candidates(word: str):
    """Слова на расстоянии Дамерау 1, первая буква неизменна."""
    n = len(word)
    # Замена одной буквы (кроме первой)
    for i in range(1, n):
        prefix = word[:i]
        suffix = word[i + 1:]
        orig = word[i]
        for ch in _RU_LETTERS:
            if ch != orig:
                yield prefix + ch + suffix
    # Перестановка соседних букв
    for i in range(1, n - 1):
        swapped = word[:i] + word[i + 1] + word[i] + word[i + 2:]
        if swapped != word:
            yield swapped
    # Удаление одной буквы (кроме первой)
    for i in range(1, n):
        yield word[:i] + word[i + 1:]
    # Вставка одной буквы (не перед первой)
    for i in range(1, n + 1):
        prefix = word[:i]
        suffix = word[i:]
        for ch in _RU_LETTERS:
            yield prefix + ch + suffix


def _best_correction(low: str, words: dict[str, int]) -> str | None:
    """Самое частое слово на расстоянии Дамерау ≤ 1. Или None."""
    best = None
    best_freq = MIN_CANDIDATE_FREQ
    for candidate in _candidates(low):
        freq = words.get(candidate)
        if freq is not None and freq > best_freq:
            best = candidate
            best_freq = freq
    return best


def _match_case(source: str, target: str) -> str:
    """Переносит регистр исходного слова на исправленное."""
    if source.isupper():
        return target.upper()
    if source[:1].isupper():
        return target[:1].upper() + target[1:]
    return target


def correct_words(text: str) -> str:
    """Чинит одиночные опечатки OCR: «КНЙГА» → «КНИГА».

    Трогаем только слова, которых нет в словаре hunspell, и только если
    слово отличается на одну букву (не первую) от частого слова. Имена
    собственные и редкие названия остаются как распознались.
    """
    words = _load_words()
    if not words or not text or not spell.available():
        return text

    def fix(match: re.Match) -> str:
        token = match.group(0)
        if len(token) < MIN_WORD_LEN:
            return token
        low = token.lower().replace("ё", "е")
        if spell.check(low):
            return token
        corrected = _best_correction(low, words)
        return _match_case(token, corrected) if corrected else token

    return _WORD_RE.sub(fix, text)


def _valid_ratio(text: str) -> float:
    """Доля русских слов от 3 букв, которые есть в словаре.

    Возвращает -1, если словаря нет: тогда рейтинг идёт только по уверенности.
    """
    if not spell.available():
        return -1.0
    tokens = [word for word in _WORD_RE.findall(text) if len(word) >= 3]
    if not tokens:
        return 0.0
    known = sum(1 for word in tokens if spell.check(word))
    return known / len(tokens)


def _quality(result: dict) -> float:
    """Уверенность Tesseract + бонус за слова, знакомые словарю."""
    confidence = result["confidence"]
    ratio = _valid_ratio(result["text"])
    return confidence + (40.0 * ratio if ratio >= 0 else 0.0)


def _is_good(result: dict) -> bool:
    """Достаточно ли хорош результат, чтобы не перебирать остальные варианты."""
    if result["confidence"] < 50:
        return False
    ratio = _valid_ratio(result["text"])
    return ratio < 0 or ratio >= 0.75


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
            if lib.TessBaseAPIInit3(handle, str(TESSDATA_DIR).encode(), b"rus") != 0:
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


def _rank(result: dict) -> tuple:
    """Ключ сравнения результатов OCR: словарная проверка важнее длины."""
    return (
        _quality(result),
        result["confidence"],
        len(_LETTERS_RE.findall(result["text"])),
    )


def _try_source(gray: np.ndarray, best: dict, psm: str = "7") -> dict:
    """Прогоняет один вариант изображения через все повороты и пороги."""
    for rotation, rotated in _rotations(gray):
        if min(rotated.shape[:2]) < 12:
            continue
        for variant in _variant_images(rotated)[:2]:
            if variant.shape[1] < 40 or variant.shape[0] < 12:
                continue
            for mode in (psm, "6"):
                raw, confidence = _ocr_gray(variant, mode)
                text = clean_text(raw)
                letters = len(_LETTERS_RE.findall(text))
                digits = sum(ch.isdigit() for ch in text)
                if letters < 2 and digits < 2:
                    continue
                candidate = {
                    "text": text,
                    "score": _score(text),
                    "confidence": confidence,
                    "rotation": rotation,
                }
                if _rank(candidate) > _rank(best):
                    best = candidate
                    if _is_good(best):
                        return best
    return best


def read_spine(crop: np.ndarray) -> dict:
    """Распознаёт текст на вырезанном корешке.

    Возвращает {"text", "score", "confidence", "rotation"}; rotation — на сколько
    градусов повернуть исходный корешок, чтобы текст стал горизонтальным.
    Сравниваем варианты по уверенности Tesseract и доле слов, известных
    словарю: уверенный, но несуществующий набор букв проигрывает настоящим
    словам («ДИТВНИК» → «ДНЕВНИК»).
    """
    empty = {"text": "", "score": 0, "confidence": 0, "rotation": 0}
    if crop is None or crop.size == 0 or not available():
        return empty

    if crop.ndim == 3:
        smoothed = _jpeg_smooth(crop)
        gray_smooth = cv2.cvtColor(smoothed, cv2.COLOR_BGR2GRAY)
        gray_raw = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    else:
        smoothed = _jpeg_smooth(crop)
        gray_smooth = smoothed[:, :, 0] if smoothed.ndim == 3 else smoothed
        gray_raw = crop
    gray_median = cv2.medianBlur(gray_raw, 3)
    sources = [gray_smooth, gray_median, gray_raw]

    best = empty
    for gray in sources:
        best = _try_source(gray, best)
        if _is_good(best):
            break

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
                candidate = {
                    "text": text,
                    "score": _score(text),
                    "confidence": confidence,
                    "rotation": rotation,
                }
                if _rank(candidate) > _rank(best):
                    best = candidate

    if best["confidence"] < 38:
        return empty
    return best


def read_text(crop: np.ndarray) -> str:
    return read_spine(crop)["text"]
