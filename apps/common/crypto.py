"""Шифрование данных при хранении: AES-256-GCM (запись человека 02.12 07:30, блок 2).

Что шифруется: содержимое записей журнала помощника (реплики, итоги, вызовы — база и файл JSON Lines) и объекты банка
(документы, получатели, счета; у каждого гостя сайта — своя копия). Служебные колонки для поиска (номер запроса,
вид события, время) остаются открытыми: в них нет персональных данных.

Ключ — переменная `HW_DATA_KEY` (32 байта: base64 или 64 шестнадцатеричных знака). На сервере сайта без ключа сервис
не стартует. Дома без ключа — свой ключ в `data/secrets/data.key` (вне git), в тестах — постоянный тестовый.

Значение на диске: `enc1:` + base64(12 байт nonce + шифротекст с меткой подлинности). Строка без `enc1:` — запись,
сделанная до шифрования: читается как есть, чтобы старый журнал не потерял цепочку.
"""

from __future__ import annotations

import base64
import binascii
import os
import secrets
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if TYPE_CHECKING:
    from apps.common.settings import Settings

PREFIX = "enc1:"
ROOT = Path(__file__).resolve().parents[2]
LOCAL_KEY = ROOT / "data" / "secrets" / "data.key"
# постоянный ключ тестов: данные тестов вымышлены, а файл на диске всё равно зашифрован
TEST_KEY = bytes(range(32))


class DataKeyError(RuntimeError):
    """Ключа нет там, где он обязателен, или он не 32 байта. Значение ключа в текст ошибки не попадает."""


class Box:
    """Шифрует и расшифровывает строки и байты одним ключом."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise DataKeyError("ключ шифрования данных должен быть 32 байта (AES-256)")
        self._aead = AESGCM(key)

    def seal_bytes(self, data: bytes) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + self._aead.encrypt(nonce, data, None)

    def open_bytes(self, data: bytes) -> bytes:
        try:
            return self._aead.decrypt(data[:12], data[12:], None)
        except InvalidTag as err:
            raise DataKeyError("запись не расшифровать: другой ключ или запись изменена") from err

    def seal(self, text: str) -> str:
        return PREFIX + base64.b64encode(self.seal_bytes(text.encode("utf-8"))).decode("ascii")

    def open(self, value: str) -> str:
        if not value.startswith(PREFIX):
            return value  # запись до шифрования
        return self.open_bytes(base64.b64decode(value[len(PREFIX) :])).decode("utf-8")


def parse_key(raw: str) -> bytes:
    raw = raw.strip()
    if len(raw) == 64:
        try:
            return bytes.fromhex(raw)
        except ValueError:
            pass
    try:
        key = base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_" if ("-" in raw or "_" in raw) else None)
    except (binascii.Error, ValueError) as err:
        raise DataKeyError("HW_DATA_KEY: не base64 и не 64 шестнадцатеричных знака") from err
    if len(key) != 32:
        raise DataKeyError("HW_DATA_KEY должен давать 32 байта (AES-256)")
    return key


def new_key() -> str:
    """Новый случайный ключ в виде base64 — для `.env` и настроек сервера."""
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def _local_key() -> bytes:
    if LOCAL_KEY.is_file():
        return parse_key(LOCAL_KEY.read_text(encoding="utf-8"))
    LOCAL_KEY.parent.mkdir(parents=True, exist_ok=True)
    value = new_key()
    LOCAL_KEY.write_text(value + "\n", encoding="utf-8")
    return parse_key(value)


_cache: dict[bytes, Box] = {}
_lock = threading.Lock()


def key_for(settings: Settings | None = None) -> bytes:
    """Ключ по порядку: настройка `HW_DATA_KEY` → переменная окружения → тестовый → свой файл дома.
    Сервер сайта (`is_public`) без ключа — ошибка: данные там хранятся только зашифрованными."""
    secret = getattr(settings, "data_key", None) if settings is not None else None
    raw = secret.get_secret_value() if secret is not None else os.environ.get("HW_DATA_KEY", "")
    if raw.strip():
        return parse_key(raw)
    if os.environ.get("HW_TESTING") == "1":
        return TEST_KEY
    if settings is not None and settings.is_public:
        raise DataKeyError("HW_DATA_KEY не задан: на сервере сайта данные хранятся только зашифрованными")
    return _local_key()


def box(settings: Settings | None = None) -> Box:
    key = key_for(settings)
    with _lock:
        found = _cache.get(key)
        if found is None:
            found = _cache[key] = Box(key)
        return found


def read_text(path: Path, settings: Settings | None = None) -> str:
    """Файл построчно зашифрованных записей (JSON Lines) — открытым текстом. Для выгрузки, проверки и тестов."""
    if not path.exists():
        return ""
    b = box(settings)
    lines = path.read_text(encoding="utf-8").splitlines()
    return "".join(b.open(line) + "\n" for line in lines if line.strip())
