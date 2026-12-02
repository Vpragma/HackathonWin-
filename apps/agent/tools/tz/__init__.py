"""Операции для банка из ТЗ хакатона (work/tz/TZ-ANALYSIS.md, разделы 5, 7 и 9).

Банк из ТЗ отличается от учебных: счетов у клиента несколько, у контрагента бывает два счёта, часть получателей есть
только в прошлых платежах, а поступлений, комиссий и лимитов в API нет. Четыре операции отвечают на вопросы приёмки
так, как их задаст жюри, и всегда говорят, откуда число и чего в данных банка нет:

- `tz_money` — остатки по каждому счёту и всего;
- `tz_payments` — платежи контрагенту: последний, список, сумма за период;
- `tz_forecast` — хватит ли денег: остаток минус известные списания;
- `tz_payment` — подготовить платёж: повтор прошлого или новый. Сам документ создаёт общая операция, здесь —
  выбор счёта получателя (вариантами, если их несколько), счёта списания и проверка денег на нём;
- `tz_spending` — отчёт о тратах: по счетам, получателям и назначению за названный период;
- `tz_favorite` — избранное: документ-шаблон. Признак ставится только после «да» человека;
- `tz_open` — открыть раздел приложения окном: реквизиты, выписка, настройка счетов, профиль, журнал, банковский день.

Подписи здесь нет и быть не может: класс операций — READ и DRAFT.
"""

from __future__ import annotations

from apps.agent.tools.registry import Operation, Registry
from apps.agent.tools.tz.favorite import OPERATION as FAVORITE
from apps.agent.tools.tz.open import OPERATION as OPEN
from apps.agent.tools.tz.pay import OPERATION as PAYMENT
from apps.agent.tools.tz.read import FORECAST, MONEY, PAYMENTS
from apps.agent.tools.tz.spend import SPENDING

OPERATIONS: list[Operation] = [MONEY, PAYMENTS, FORECAST, SPENDING, PAYMENT, FAVORITE, OPEN]
NAMES = frozenset(op.name for op in OPERATIONS)


def register_all(registry: Registry) -> None:
    for op in OPERATIONS:
        registry.register(op)
