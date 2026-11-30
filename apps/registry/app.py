"""Имитация реестров для проверки получателя (пункт 4.1, операция 35).

Что смотрит помощник перед платежом новому получателю: статус в ЕГР, реестр коммерческих организаций и ИП с
повышенным риском совершения правонарушений в экономической сфере, сведения о банкротстве и об исполнительных
производствах. Здесь — имитация: все компании и записи вымышлены, запросов в настоящие реестры нет.

    GET /v1/check?unp=991000016  →  {"unp", "checked_at", "records": [{"registry", "finding", "as_of"}, …]}

Записи привязаны к УНП контрагентов из исходных данных учебного банка (`apps/mockbank/seed.py`): так «светофор»
в карточке подписи показывает то же, что видно в справочнике контрагентов. Про неизвестный УНП записей нет.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

from apps.common.clock import Clock
from apps.common.settings import Settings, get_settings

# Кто из вымышленных контрагентов с какой записью. Ключ — идентификатор контрагента в исходных данных банка.
# Остальные известные контрагенты — «действует», записей нет.
RECORDS: dict[str, list[tuple[str, str, int]]] = {
    # (реестр, что найдено, сколько дней назад обновлены сведения)
    "cp_promsnab": [("egr", "active", 2), ("high_risk", "high_risk", 9)],
    "cp_savitsky_o": [("egr", "excluded", 4)],  # ИП не ликвидируют, а исключают из ЕГР
    "cp_steklodekor": [("egr", "active", 2), ("enforcement", "enforcement", 15)],
    "cp_zoonovacia": [("egr", "active", 2), ("high_risk", "high_risk", 9)],
    "cp_gurko_d": [("egr", "active", 2), ("enforcement", "enforcement", 15)],
}
REGISTRIES = ("egr", "high_risk", "bankruptcy", "enforcement")
RED = {"liquidation", "excluded", "bankruptcy"}
YELLOW = {"high_risk", "enforcement"}


@lru_cache(maxsize=8)
def known_unps(today: date) -> dict[str, str]:
    """УНП → идентификатор контрагента: из тех же исходных данных, что у банка."""
    from apps.mockbank.seed import generate

    out: dict[str, str] = {}
    for variant in (None, "b"):  # получатели клиентов обоих учебных банков
        for cp in generate(today, variant=variant).counterparties:
            if cp.unp:
                out.setdefault(cp.unp, cp.id)
    return out


def records_for(unp: str, today: date) -> list[dict[str, Any]]:
    """Записи реестров по УНП на день `today`. Чистая функция: ею же пользуется помощник в тестах, без сети."""
    cp_id = known_unps(today).get(unp)
    if cp_id is None:
        return []
    rows = RECORDS.get(cp_id) or [("egr", "active", 2)]
    return [
        {"registry": registry, "finding": finding, "as_of": (today - timedelta(days=age)).isoformat()}
        for registry, finding, age in rows
    ]


def level_of(records: list[dict[str, Any]]) -> str:
    """Цвет «светофора»: красный — ликвидация, исключение из ЕГР, банкротство; жёлтый — повышенный риск или
    исполнительные производства; зелёный — записей нет."""
    findings = {str(r.get("finding")) for r in records}
    if findings & RED:
        return "red"
    if findings & YELLOW:
        return "yellow"
    return "green"


def create_app(settings: Settings | None = None, clock: Clock | None = None) -> FastAPI:
    settings = settings or get_settings()
    clock = clock or settings.make_clock()
    app = FastAPI(
        title="Реестры — имитация для проверки получателя",
        version="1.0",
        description="Имитация государственных реестров: все компании и записи вымышлены.",
    )
    app.state.down = False

    @app.get("/health", tags=["service"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "registry", "registries": list(REGISTRIES)}

    @app.get("/v1/check", tags=["read"])
    def check(unp: str = Query(min_length=9, max_length=9, pattern=r"^\d{9}$")) -> Any:
        if app.state.down:
            return JSONResponse({"error": {"code": "REGISTRY_UNAVAILABLE"}}, status_code=503)
        today = clock.today()
        records = records_for(unp, today)
        return {"unp": unp, "checked_at": clock.now().isoformat(), "level": level_of(records), "records": records}

    return app
