"""Проверка русских слов через libhunspell.

Словарь — ru_RU из репозитория LibreOffice dictionaries (data/hunspell/).
Нужен, чтобы отличать настоящие слова от ошибок OCR: «ДНЕВНИК» — слово,
«ДИТВНИК» — нет, а имена собственные («Стива», «Булгаков») просто считаются
незнакомыми и не трогаются.

Если библиотеки или словаря нет, функции возвращают False — приложение
продолжает работать без проверки слов.
"""

from __future__ import annotations

import ctypes
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DICT_DIR = BASE_DIR / "data" / "hunspell"
AFF_PATH = DICT_DIR / "ru_RU.aff"
DIC_PATH = DICT_DIR / "ru_RU.dic"

_LIB_NAMES = (
    "libhunspell-1.7.so.0",
    "libhunspell-1.7.so",
    "libhunspell-1.6.so.0",
    "libhunspell-1.5.so.0",
    "libhunspell.so",
)

_lock = threading.Lock()
_lib = None
_handle = None
_loaded = False


def _load():
    """Ленивая загрузка библиотеки и словаря. None, если недоступно."""
    global _lib, _handle, _loaded
    if _loaded:
        return _lib

    with _lock:
        if _loaded:
            return _lib
        _loaded = True

        if not (AFF_PATH.exists() and DIC_PATH.exists()):
            return None

        lib = None
        for name in _LIB_NAMES:
            try:
                lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        if lib is None:
            return None

        lib.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        lib.Hunspell_create.restype = ctypes.c_void_p
        lib.Hunspell_destroy.argtypes = [ctypes.c_void_p]
        lib.Hunspell_destroy.restype = None
        lib.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.Hunspell_spell.restype = ctypes.c_int

        handle = lib.Hunspell_create(
            str(AFF_PATH).encode("utf-8"),
            str(DIC_PATH).encode("utf-8"),
        )
        if not handle:
            return None

        _lib = lib
        _handle = handle
    return _lib


def available() -> bool:
    return _load() is not None


def check(word: str) -> bool:
    """Есть ли слово в словаре. Регистр не важен."""
    if not word:
        return False
    lib = _load()
    if lib is None:
        return False
    with _lock:
        return bool(lib.Hunspell_spell(_handle, word.lower().encode("utf-8")))
