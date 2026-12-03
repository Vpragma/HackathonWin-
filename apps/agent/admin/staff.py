"""Сотрудники банка: роли, права, вход в пульт (docs/20, часть 1).

Пропуск сотрудника — отдельный: он начинается со `staff_`, живёт в памяти сервиса восемь часов и известен только
пульту. Банк такого пропуска не знает, поэтому клиентская часть сотруднику не открывается, а пропуск клиента не
известен пульту. Сотрудник не подписывает за клиента и не видит кодов подписи: способа сделать это из пульта нет —
у пульта нет ни пропуска «подпись», ни пропуска «телефон», ни модуля подтверждения.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import hmac
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

TOKEN_PREFIX = "staff_"  # noqa: S105 — начало пропуска, а не пропуск
TTL = timedelta(hours=8)


class Role(StrEnum):
    OPERATOR = "operator"
    ANALYST = "analyst"
    SECURITY = "security"
    ADMIN = "admin"


# Что роль видит (разделы пульта) и что может менять. Права проверяет сервер; экран только прячет лишнее.
SECTIONS: dict[Role, tuple[str, ...]] = {
    Role.OPERATOR: ("queue",),  # 03.12: оператор — только обращения; разговоры и журнал ему закрыты
    Role.ANALYST: ("overview", "journal", "ratings", "operations", "rules", "exam", "reports"),
    Role.SECURITY: ("overview", "journal", "ratings", "operations", "rules", "security", "clients", "stop", "exam", "reports"),
    Role.ADMIN: (
        "overview", "journal", "queue", "ratings", "operations", "rules", "model", "exam", "security", "clients",
        "texts", "stand", "stop", "reports",
    ),
}  # fmt: skip

# Права на действия — отдельно от разделов: аналитик видит операции и правила, но ничего не меняет.
RIGHTS: dict[str, frozenset[Role]] = {
    "answer": frozenset({Role.OPERATOR, Role.ADMIN}),  # отвечать клиенту в очереди обращений
    "reveal": frozenset({Role.SECURITY, Role.ADMIN}),  # показать персональные данные (с записью); оператору — нет (03.12)
    "rate": frozenset({Role.ANALYST, Role.SECURITY, Role.ADMIN}),  # разобрать оценку клиента
    "clear_ratings": frozenset({Role.ADMIN}),  # удалить все оценки (перед показом)
    "rules": frozenset({Role.SECURITY, Role.ADMIN}),
    "operations": frozenset({Role.ADMIN, Role.SECURITY}),
    "model": frozenset({Role.ADMIN}),
    "texts": frozenset({Role.ADMIN}),
    "stand": frozenset({Role.ADMIN}),
    "stop": frozenset({Role.SECURITY, Role.ADMIN}),
    "clients": frozenset({Role.SECURITY, Role.ADMIN}),
    "attacks": frozenset({Role.SECURITY, Role.ADMIN}),
    "exam": frozenset({Role.ANALYST, Role.SECURITY, Role.ADMIN}),
    "reports": frozenset({Role.ANALYST, Role.SECURITY, Role.ADMIN}),
    "confirm": frozenset({Role.SECURITY, Role.ADMIN}),  # второй из «четырёх глаз»
    "guests": frozenset({Role.ANALYST, Role.ADMIN}),  # выгрузка разговоров гостей сайта
}


@dataclass(frozen=True)
class Staff:
    id: str
    name: str
    role: Role

    def can(self, right: str) -> bool:
        return self.role in RIGHTS.get(right, frozenset())

    def sees(self, section: str) -> bool:
        return section in SECTIONS[self.role]


# Учебные сотрудники — по одному на роль; все люди вымышлены.
STAFF: tuple[Staff, ...] = (
    Staff("st_operator", "Анна Рудько", Role.OPERATOR),
    Staff("st_analyst", "Павел Синица", Role.ANALYST),
    Staff("st_security", "Ирина Ковальчук", Role.SECURITY),
    Staff("st_admin", "Дмитрий Гурин", Role.ADMIN),
)


@dataclass
class _Grant:
    staff: Staff
    token: str
    expires_at: datetime


class StaffStore:
    """Пропуска сотрудников — только в памяти сервиса: на диск и в журнал они не попадают."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._grants: dict[str, _Grant] = {}

    @staticmethod
    def people() -> tuple[Staff, ...]:
        return STAFF

    @staticmethod
    def by_id(staff_id: str) -> Staff | None:
        return next((s for s in STAFF if s.id == staff_id), None)

    def login(self, staff_id: str, now: datetime) -> tuple[Staff, str, datetime] | None:
        staff = self.by_id(staff_id)
        if staff is None:
            return None
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        expires = now + TTL
        with self._lock:
            self._grants = {t: g for t, g in self._grants.items() if g.expires_at > now}
            self._grants[token] = _Grant(staff, token, expires)
        return staff, token, expires

    def logout(self, token: str) -> None:
        with self._lock:
            self._grants.pop(token, None)

    def who(self, authorization: str | None, now: datetime) -> Staff | None:
        """Сотрудник по заголовку. Пропуск клиента, чужой, просроченный — None."""
        if not authorization or not authorization.lower().startswith("bearer "):
            return None
        token = authorization[7:].strip()
        if not token.startswith(TOKEN_PREFIX):
            return None
        with self._lock:
            for known, grant in self._grants.items():
                if hmac.compare_digest(known.encode(), token.encode()):
                    return grant.staff if grant.expires_at > now else None
        return None
