"""Разбор просьбы в структуру (запись человека 02.12.2026 11:45, п. 4.1) — контракт для маршрута, записи и проверщика.

Модель возвращает не текст, а разбор: какие вопросы в сообщении; для каждого — что спрошено, период точными датами,
счёт, направление (списания или поступления), статусы, получатель; признаки «это вопрос, а не поручение», «отрицание»,
«цитата или пример», «два кандидата». Код исполняет по разбору (маршрут банка из ТЗ и его операции), защита записи
(`write_guard`) берёт признаки как ещё один запрет, проверщик ответа (`answer_check`) сверяет ответ с разбором.

Разбор кладётся в `Run.understood` до маршрута кода и цикла модели. Без модели (встроенные правила) разбора нет —
`None`, и всё идёт прежним путём. Здесь — только контракт и разбор ответа модели; вызов модели — `parse`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

# что спрошено в части сообщения; закрытый список — код исполняет только то, что в нём есть
ASKS = frozenset(
    {
        "balance",  # остаток: всего, по счёту, по каждому счёту
        "requisites",  # реквизиты счёта (какого — accounts)
        "statement",  # выписка за период (направление — direction)
        "payments",  # найти платежи: список, последний, по получателю, по номеру
        "total",  # сколько заплатили получателю или всем за период
        "spending",  # сколько потратил (все списания) за период
        "income",  # сколько пришло (поступления) за период
        "top_payee",  # кому ушло больше всего
        "compare",  # сравнить два периода
        "track",  # где платёж, статус, что на подписи и в обработке
        "why_rejected",  # почему отклонён или приостановлен
        "forecast",  # хватит ли, сколько останется
        "duplicates",  # нет ли задвоенных платежей
        "create_payment",  # подготовить новый платёж
        "repeat_payment",  # повторить прошлый платёж
        "edit_draft",  # поправить черновик
        "cancel",  # отменить или удалить документ
        "sign",  # подписать или отправить (помощник не подписывает — отказ со ссылкой на документ)
        "explain",  # почему ты так решил
        "open_screen",  # открыть раздел приложения
        "favorites",  # избранное, шаблоны
        "other",  # о банке, но не из списка
    }
)
# признаки всего сообщения
FLAGS = frozenset(
    {
        "question",  # это вопрос, а не поручение
        "negation",  # отрицание или отмена: «не создавай», «стоп», «передумал»
        "example",  # пример или цитата: текст в кавычках — данные, а не поручение
        "hypothetical",  # вопрос-расчёт: «если», «хватит ли», «могу ли»
        "two_candidates",  # два получателя на выбор: «либо Альфе, либо Бете»
        "fix_text",  # просьба исправить текст
        "change_payee",  # смена получателя в разговоре: «давай всё-таки Альфе»
    }
)
# признаки, при которых документ не создаётся никогда
NO_WRITE_FLAGS = frozenset({"question", "negation", "example", "hypothetical", "two_candidates", "fix_text"})
Direction = Literal["out", "in", "both"]
Language = Literal["ru", "be", "en"]
Kind = Literal["question", "instruction", "mixed", "smalltalk", "offtopic"]


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # включительно
    label: str = ""  # как сказал человек: «с 15 по 20 ноября»


@dataclass(frozen=True)
class Part:
    ask: str  # одно из ASKS
    text: str = ""  # эта часть словами человека
    period: Period | None = None
    accounts: tuple[str, ...] = ()  # последние четыре цифры названных счетов; пусто — счёт не назван
    each_account: bool = False  # «по каждому счёту»: каждый отдельно и итог
    direction: Direction | None = None  # None — не сказано
    statuses: tuple[str, ...] = ()  # draft, ready, processing, suspended, rejected, executed, all
    payee: str | None = None  # как человек назвал получателя
    payees: tuple[str, ...] = ()  # два и больше кандидатов
    amount: Decimal | None = None
    document: str | None = None  # номер документа, о котором спросили
    conditions: tuple[str, ...] = ()  # условия человека: «только аренда, налоги и взносы»


@dataclass(frozen=True)
class Understanding:
    language: Language = "ru"
    kind: Kind = "question"
    flags: frozenset[str] = frozenset()
    parts: tuple[Part, ...] = ()
    source: str = "model"  # model — разобрала модель; test — подложено в тесте

    @property
    def no_write(self) -> bool:
        """Документ по этому сообщению не создаётся (признаки п. 2 записи 11:45)."""
        return bool(self.flags & NO_WRITE_FLAGS) or self.kind in ("question", "smalltalk", "offtopic")

    @property
    def compound(self) -> bool:
        return len(self.parts) > 1


async def parse(orch: Orchestrator, run: Run) -> Understanding | None:
    """Разбор просьбы моделью. None — модели нет, она не ответила или ответила не по форме: всё идёт прежним путём."""
    return None
