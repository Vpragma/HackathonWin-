"""Вложения разговора: файл счёта, который человек прикрепил в чат (docs/14, раздел 1).

Файл живёт в памяти сервиса и принадлежит тому, кто вошёл (клиент) и его разговору: чужое вложение не находится,
как и чужой документ. Ограничения — вид файла, размер, число вложений на разговор; одна попытка распознавания.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime

from apps.agent.invoices import sheet

MAX_BYTES = 8 * 1024 * 1024  # 8 МБ: снимок телефона и многостраничный PDF помещаются
MAX_PER_SESSION = 10
KINDS = {
    "application/pdf": "pdf",
    "image/jpeg": "image",
    "image/png": "image",
    "image/webp": "image",
    sheet.CSV_MIME: "sheet",
    sheet.XLSX_MIME: "sheet",
}
MAGIC = {
    "pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/webp": (b"RIFF",),
}


class AttachmentError(ValueError):
    """Файл не принят: вид, размер, подделанное содержимое, предел вложений."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Attachment:
    id: str
    owner: str  # клиент, который вошёл
    session_id: str
    name: str
    mime: str
    data: bytes
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    read_result: object | None = None  # разбор уже сделан: одна попытка распознавания на файл
    # отпечаток и размер — на момент приёма: сам файл удаляется сразу после разбора (запись 02.12 07:30, блок 2)
    digest: str = ""
    length: int = 0

    def __post_init__(self) -> None:
        self.digest = self.digest or hashlib.sha256(self.data).hexdigest()
        self.length = self.length or len(self.data)

    def forget(self) -> None:
        """Файл разобран — его байты больше не хранятся. Остаются имя, вид, отпечаток и распознанные поля (в памяти
        сервиса, до конца разговора; на диск не пишутся)."""
        self.data = b""

    @property
    def kind(self) -> str:
        return KINDS[self.mime]

    @property
    def operation(self) -> str:
        """Какая операция читает этот файл: таблица — пакет платежей, счёт — один платёж."""
        return "create_batch_from_file" if self.kind == "sheet" else "create_payment_from_file"

    @property
    def sha256(self) -> str:
        return self.digest

    @property
    def size(self) -> int:
        return self.length


SHEET_ERRORS = {"macros": "ATTACHMENT_MACROS", "old_format": "ATTACHMENT_OLD_SHEET", "too_heavy": "ATTACHMENT_HEAVY"}


def sniff(mime: str, data: bytes, name: str = "") -> str:
    """Вид файла по содержимому, а не по имени: «счёт.pdf», который на деле исполняемый файл, не принимается."""
    mime = (mime or "").lower().split(";")[0].strip()
    if sheet.is_sheet(name, mime):
        # ведомость: CSV или XLSX без макросов; объявленный вид не важен, решает содержимое
        if len(data) > sheet.MAX_BYTES:
            raise AttachmentError("ATTACHMENT_SHEET_BIG")
        try:
            return sheet.sniff(data)
        except sheet.SheetError as err:
            raise AttachmentError(SHEET_ERRORS.get(err.code, "ATTACHMENT_SHEET")) from err
    if mime not in KINDS:
        raise AttachmentError("ATTACHMENT_TYPE")
    signatures = MAGIC["pdf"] if KINDS[mime] == "pdf" else MAGIC[mime]
    if not any(data.startswith(s) for s in signatures):
        raise AttachmentError("ATTACHMENT_CONTENT")
    if mime == "image/webp" and data[8:12] != b"WEBP":
        raise AttachmentError("ATTACHMENT_CONTENT")
    return mime


TOTAL_BYTES = 48 * 1024 * 1024  # все файлы всех разговоров вместе: память сервера не бесконечна, старые уходят


class AttachmentStore:
    def __init__(self) -> None:
        self._items: dict[str, Attachment] = {}
        self._lock = threading.Lock()

    def add(self, *, owner: str, session_id: str, name: str, mime: str, data: bytes) -> Attachment:
        if not data:
            raise AttachmentError("ATTACHMENT_EMPTY")
        if len(data) > MAX_BYTES:
            raise AttachmentError("ATTACHMENT_SHEET_BIG" if sheet.is_sheet(name, mime) else "ATTACHMENT_TOO_BIG")
        mime = sniff(mime, data, name)
        with self._lock:
            mine = [a for a in self._items.values() if a.owner == owner and a.session_id == session_id]
            if len(mine) >= MAX_PER_SESSION:
                raise AttachmentError("ATTACHMENT_LIMIT")
            att = Attachment(
                id=f"att_{secrets.token_hex(8)}",
                owner=owner,
                session_id=session_id,
                name=(name or "файл")[:120],
                mime=mime,
                data=data,
            )
            self._items[att.id] = att
            total = sum(len(a.data) for a in self._items.values())
            for old in sorted(self._items.values(), key=lambda a: a.created_at):
                if total <= TOTAL_BYTES or old.id == att.id:
                    break
                total -= len(old.data)
                del self._items[old.id]
            return att

    def get(self, attachment_id: str, *, owner: str) -> Attachment | None:
        """Своё вложение — или None: чужое не отличить от несуществующего."""
        with self._lock:
            att = self._items.get(attachment_id)
        return att if att is not None and att.owner == owner else None

    def latest(self, *, owner: str, session_id: str) -> Attachment | None:
        with self._lock:
            mine = [a for a in self._items.values() if a.owner == owner and a.session_id == session_id]
        return max(mine, key=lambda a: a.created_at) if mine else None
