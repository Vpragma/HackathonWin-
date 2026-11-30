"""Помощник пишет первым в Telegram (docs/20, часть 2, п. 3).

Четыре повода: пришли деньги; завтра срок платежа (обязательства и счета); платёж отклонён; документ ждёт подписи второй
день. Кому — только тем, кто привязал телефон (`LinkStore.targets`), и не участникам стенда.

- Банк читает код, а не модель: раз в минуту, пропуском привязанного клиента и только методами чтения (`READS`). Пропуск
  истёк или отозван — тихо перестаём.
- Суммы, даты и номера — из ответа банка. Имена чистятся, назначения платежей и тексты счетов в сообщение не попадают:
  их пишут чужие люди, а сообщение приходит от имени банка.
- В сообщении нет ни просьбы о коде, ни способа подписать: «Открыть в банке» ведёт на сайт банка, остальные кнопки
  меняют только настройку «что присылать».
- Одно и то же дважды не присылается: ключ события записан на диск до отправки и переживает перезапуск. Не больше пяти
  сообщений в сутки на человека; с 22:00 до 08:00 по Минску молчим (и не читаем), утром — одним сообщением.
- В журнал — повод и номер документа, имена и суммы — метками. Номера чата и пропуска нет ни в журнале, ни на диске.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from apps.agent import texts as tx
from apps.agent.privacy.injection import detect_injection
from apps.agent.privacy.sanitize import sanitize_bank_text
from apps.common.bank import EDITABLE_STATUSES, BankError, BankErrorCode, DocStatus, Document, Invoice
from apps.common.clock import MINSK, Clock
from apps.common.guests import is_guest
from apps.common.money import format_date, format_money
from apps.common.naming import TAIL_RE, clean_party_name
from apps.common.settings import Settings
from apps.telegram.bot import MAX_LEN, Reply, TelegramApi, TelegramError
from apps.telegram.links import Binding, LinkStore

log = logging.getLogger("apps.telegram")

KINDS = ("money", "due", "rejected", "waiting")  # как в docs/20
URGENT = ("rejected", "due", "waiting", "money")  # порядок строк в сообщении: сначала то, что требует действия
HAPPENED = ("rejected", "money")  # случилось: что было до привязки — не новость
SECTIONS = {"rejected": "/documents", "due": "/documents", "waiting": "/sign", "money": "/statement"}
PARTS = {"rejected": ("rejected",), "due": ("obligations", "invoices"), "waiting": ("waiting",), "money": ("money",)}
PAYMENTS = ("payment_order", "budget_payment")

POLL_S = 60.0
PER_DAY = 5
QUIET_FROM, QUIET_TO = time(22, 0), time(8, 0)
MAX_LINES = 6  # строк в одном сообщении; остальное — «Ещё событий: N»
LOOK_BACK = timedelta(days=7)
KEEP = timedelta(days=120)
MAX_NAME = 80

# X-Channel чтений следящей задачи: по нему банк отличает их от действий человека
CHANNEL = "notify"
# Всё, что следящая задача умеет в банке. Ни одного метода записи и подписи: на это есть тест.
READS = frozenset({"list_accounts", "list_transactions", "list_documents", "list_invoices", "list_obligations",
                   "get_counterparty"})  # fmt: skip

# Ссылки, имена пользователей, метки и команды: в Telegram они становятся нажимаемыми, а имя отправителя пишет сам
# отправитель. Телефон — туда же: «позвоните в банк по номеру…» от чужого человека.
URL = (
    r"https?:|www\.|\bt\.me\b|@\w"
    r"|\b[\w-]{2,}\.(?:by|бел|ru|рф|su|com|net|org|info|biz|io|me|tg|app|dev|site|online|shop|store|xyz|link|bank)\b"
)
LINK_RE = re.compile(rf"(?i){URL}|(?:^|\s)/\w|#\w")
PHONE_RE = re.compile(r"\d[\d\s()+-]{5,}\d")
# Чего не может быть в наших шаблонах: просьбы о коде и пароле, чужой ссылки и телефона.
BAIT_RE = re.compile(rf"(?i)\bкод|парол|\bпин\b|\bсмс\b|\bsms\b|\botp\b|{URL}|{PHONE_RE.pattern}")
NUMBER_RE = re.compile(r"[\w./ -]{1,30}")
DOC_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")


def say(key: str, **values: Any) -> str:
    """Текст раздела notify. Правка из пульта, которая просит код или ведёт по ссылке, не действует: сообщение приходит
    клиенту от имени банка, и выманить им код не должен никто — берётся исходный текст."""
    template = tx.node(f"notify.{key}")
    if isinstance(template, str) and BAIT_RE.search(template):
        template = tx.base()["notify"]
        for part in key.split("."):
            template = template[part]
    return tx.fill(str(template), **values)


def enabled(settings: Settings) -> bool:
    """HW_NOTIFY; не задано — включено там, где опрашивается бот."""
    return settings.telegram_bot_on if settings.notify is None else settings.notify


def quiet(now: datetime) -> bool:
    """Ночь по Минску: 22:00–08:00."""
    t = now.astimezone(MINSK).time()
    return t >= QUIET_FROM or t < QUIET_TO


def button_ok(link: str) -> bool:
    """Адрес своего компьютера (localhost, IP) Telegram в кнопке не принимает: тогда ссылка идёт строкой."""
    parts = urlsplit(link)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or "." not in host or host.endswith((".localhost", ".local")):
        return False
    try:
        ip_address(host)
    except ValueError:
        return True
    return False


def safe(name: str | None) -> str:
    """Имя из банка для сообщения. Со ссылкой, телефоном или командой внутри — не показываем вовсе."""
    raw = sanitize_bank_text(name).strip()
    clean, _ = clean_party_name(raw)
    if raw == clean + ".":
        clean = raw  # «ИП Ковалёв С. М.» — точка в конце часть имени
    if TAIL_RE.search(clean) or LINK_RE.search(clean) or PHONE_RE.search(clean):
        return ""
    if detect_injection(clean, field="counterparty_name"):
        return ""
    return clean if len(clean) <= MAX_NAME else clean[: MAX_NAME - 1].rstrip() + "…"


def number(value: str) -> str:
    value = value.strip()
    return value if NUMBER_RE.fullmatch(value) and not LINK_RE.search(value) else "—"


def together(*parts: str) -> str:
    return ", ".join(p for p in parts if p)


# --- что нашли ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Found:
    """Одно событие: строка для человека и та же строка для журнала, где имена и суммы — метки."""

    kind: str
    key: str
    order: str
    line: str
    note: str
    document_id: str | None = None


AMOUNT, PARTY = "[СУММА]", "[КОНТРАГЕНТ]"


def subject(doc: Document) -> tuple[str, str]:
    """О чём документ: получатель или название и сумма. Второе — для журнала."""
    name = safe(doc.payee.name) if doc.type in PAYMENTS and doc.payee is not None else ""
    title = "" if name else safe(doc.title)
    amount = format_money(doc.amount, doc.currency) if doc.amount is not None else ""
    what = together(name or title, amount) or say("document")
    return what, together(PARTY if name else title, AMOUNT if amount else "")


def reason(doc: Document) -> str:
    """Причина отказа нашими словами по коду банка; текст банка (`bank_message`) не показываем."""
    rr = doc.reject_reason
    if rr is None:
        return say("no_reason")
    why = str((rr.details or {}).get("reason") or "")
    exact = {
        BankErrorCode.INVALID_REQUISITES: f"requisite_problems.{why}",
        BankErrorCode.ACCOUNT_BLOCKED: f"block_reasons.{why}",
    }.get(rr.code)
    fallback = tx.t_or(f"reject_reasons.{rr.code.value}", say("no_reason"))
    return tx.t_or(exact, fallback) if exact and re.fullmatch(r"[a-z_]{2,40}", why) else fallback


class ReadOnly:
    """Банк глазами следящей задачи: только чтение. Других методов у неё нет."""

    def __init__(self, gateway: Any) -> None:
        self._gateway = gateway

    def __getattr__(self, name: str) -> Any:
        if name not in READS:
            raise AttributeError(name)
        return getattr(self._gateway, name)


class Reader:
    """Поводы написать первым — по ответам банка. Сам ничего не помнит и никому не пишет."""

    def __init__(self, bank: ReadOnly, now: datetime, linked_at: datetime, known: Callable[[str], bool]) -> None:
        self.bank = bank
        self.known = known  # об этом уже писали: имя получателя второй раз не спрашиваем
        self.today: date = now.astimezone(MINSK).date()
        self.tomorrow = self.today + timedelta(days=1)
        self.linked: date = linked_at.astimezone(MINSK).date()
        # сегодняшний срок — только если вчера сказать не успели (ночь или предел сообщений)
        self.first_due = self.today if self.linked < self.today else self.tomorrow
        self.read: set[str] = set()  # о чём банк ответил

    async def find(self, kinds: Iterable[str]) -> list[Found]:
        out: dict[str, Found] = {}
        for kind in kinds:
            for part in PARTS[kind]:
                try:
                    found = await getattr(self, part)()
                except BankError as err:
                    if err.code in (BankErrorCode.ACCESS_DENIED, BankErrorCode.BANK_UNAVAILABLE):
                        raise
                    continue  # этого банк не умеет или сейчас не знает — остальное как обычно
                self.read.add(kind)
                out |= {f.key: f for f in found}
        return list(out.values())

    async def money(self) -> list[Found]:
        """Поступления. Переводы между своими счетами, обмен, депозит и выданный кредит — не поступления."""
        since = max(self.linked - timedelta(days=1), self.today - LOOK_BACK)
        out = []
        for acc in await self.bank.list_accounts():
            if acc.kind == "deposit" or acc.status == "closed":
                continue
            for t in await self.bank.list_transactions(acc.id, since, self.today, direction="credit", limit=200):
                if t.direction != "credit" or t.spending in ("transfer", "credit"):
                    continue
                day = t.booked_at.astimezone(MINSK)
                payer = safe(t.counterparty_name)
                key = "money" if payer else "money_plain"
                out.append(Found(
                    "money", f"money:{t.id}:{day:%Y%m%d}", t.booked_at.isoformat(),
                    say(key, amount=format_money(t.amount, t.currency), payer=payer, date=format_date(day)),
                    say(key, amount=AMOUNT, payer=PARTY, date=format_date(day)),
                ))  # fmt: skip
        return out

    async def obligations(self) -> list[Found]:
        """Завтра срок обязательного платежа. Сумму даёт банк, помощник её не считает."""
        out = []
        for o in await self.bank.list_obligations(self.first_due, self.tomorrow):
            if o.status == "paid" or not self.first_due <= o.due_date <= self.tomorrow:
                continue
            title = safe(o.title) or say("obligation")
            say_it = self._when("due", o.due_date)
            out.append(Found(
                "due", f"due:obligation:{o.id}:{o.due_date:%Y%m%d}", o.due_date.isoformat(),
                say_it(what=together(title, format_money(o.amount, o.currency))), say_it(what=together(title, AMOUNT)),
            ))  # fmt: skip
        return out

    async def invoices(self) -> list[Found]:
        """Завтра срок оплаты счёта, который выставили клиенту. Оплачен частью — названо, сколько осталось."""
        out: dict[str, Found] = {}
        for status in ("unpaid", "partially_paid"):
            for inv in await self.bank.list_invoices("incoming", status=status, due_before=self.tomorrow):
                if inv.direction != "incoming" or inv.status in ("paid", "cancelled"):
                    continue
                if inv.amount <= inv.paid_amount or not self.first_due <= inv.due_date <= self.tomorrow:
                    continue
                key = f"due:invoice:{inv.id}:{inv.due_date:%Y%m%d}"
                if key not in out and not self.known(key):
                    out[key] = await self._invoice(key, inv)
        return list(out.values())

    async def _invoice(self, key: str, inv: Invoice) -> Found:
        try:
            name = safe((await self.bank.get_counterparty(inv.counterparty_id)).name)
        except BankError as err:
            if err.code in (BankErrorCode.ACCESS_DENIED, BankErrorCode.BANK_UNAVAILABLE):
                raise
            name = ""
        bad = "suspicious_content" in inv.flags or any(
            detect_injection(t, field="invoice_text") for t in (inv.description, inv.attachment_text)
        )
        tail = " " + say("bill_suspicious") if bad else ""  # торопить с оплатой такого счёта нельзя
        say_it = self._when("bill", inv.due_date)
        amount = format_money(inv.amount - inv.paid_amount, inv.currency)
        return Found(
            "due", key, inv.due_date.isoformat(),
            say_it(number=number(inv.number), what=together(name, amount)) + tail,
            say_it(number=number(inv.number), what=together(PARTY if name else "", AMOUNT)) + tail,
        )  # fmt: skip

    def _when(self, key: str, due: date) -> Callable[..., str]:
        full = f"{key}_today" if due == self.today else f"{key}_tomorrow"
        return lambda **values: say(full, date=format_date(due), **values)

    async def rejected(self) -> list[Found]:
        out = []
        for doc in await self.bank.list_documents(status=DocStatus.REJECTED, limit=50):
            if doc.status is not DocStatus.REJECTED:
                continue
            at = doc.status_history[-1].at if doc.status_history else doc.created_at
            key = "rejected" if doc.type in PAYMENTS else "rejected_document"
            what, note = subject(doc)
            out.append(Found(
                "rejected", f"rejected:{doc.id}:{doc.created_at:%Y%m%d}", at.isoformat(),
                say(key, number=number(doc.number), what=what, reason=reason(doc)),
                say(key, number=number(doc.number), what=note, reason=reason(doc)), doc.id,
            ))  # fmt: skip
        return out

    async def waiting(self) -> list[Found]:
        """Создан не сегодня, а подписи всё нет. Платёж, который остановил антимошенник, подписать не зовём."""
        out = []
        for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
            for doc in await self.bank.list_documents(status=status, limit=100):
                day = doc.created_at.astimezone(MINSK)
                if doc.status not in EDITABLE_STATUSES or day.date() >= self.today or doc.fraud_hold is not None:
                    continue
                if doc.type == "request" and (doc.details or {}).get("kind") == "operator":
                    continue  # запись об обращении к сотруднику банка: подписывать её не обязательно
                what, note = subject(doc)
                out.append(Found(
                    "waiting", f"waiting:{doc.id}:{day:%Y%m%d%H%M}", doc.created_at.isoformat(),
                    say("waiting", number=number(doc.number), date=format_date(day), what=what),
                    say("waiting", number=number(doc.number), date=format_date(day), what=note), doc.id,
                ))  # fmt: skip
        return out


# --- память: что уже присылали, сколько за сутки, что присылать ------------------------------------------------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS sent (user TEXT NOT NULL, key TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (user, key));
CREATE TABLE IF NOT EXISTS days (user TEXT NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (user, day));
CREATE TABLE IF NOT EXISTS prefs (user TEXT PRIMARY KEY, muted INTEGER NOT NULL, off TEXT NOT NULL);
"""
DB_NAME = "notify.db"


@dataclass(frozen=True)
class Prefs:
    """Настройка клиента «что присылать»."""

    muted: bool = False
    off: frozenset[str] = frozenset()

    @property
    def kinds(self) -> tuple[str, ...]:
        return () if self.muted else tuple(k for k in KINDS if k not in self.off)


class NotifyStore:
    """SQLite в каталоге данных. Клиент — меткой журнала (`user_…`): имён, номеров чатов и пропусков здесь нет."""

    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.Lock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path) if path is not None else ":memory:", check_same_thread=False)
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def prune(self, now: datetime) -> None:
        """Старое — вон: документы живут десять дней, деньги и отказы до привязки и так не новость."""
        edge = (now.astimezone(MINSK) - KEEP).isoformat()
        with self._lock, self._db:
            self._db.execute("DELETE FROM sent WHERE at < ?", (edge,))
            self._db.execute("DELETE FROM days WHERE day < ?", (edge[:10],))

    def forget_all(self) -> None:
        """Всё к началу — перед показом (apps/telegram/reset.py)."""
        with self._lock, self._db:
            for table in ("sent", "days", "prefs"):
                self._db.execute(f"DELETE FROM {table}")  # noqa: S608 — имена из кода

    # --- настройка ---------------------------------------------------------------------------------------------
    def prefs(self, user: str) -> Prefs:
        with self._lock:
            row = self._db.execute("SELECT muted, off FROM prefs WHERE user=?", (user,)).fetchone()
        return Prefs(bool(row[0]), frozenset(json.loads(row[1])) & frozenset(KINDS)) if row else Prefs()

    def set_prefs(self, user: str, prefs: Prefs) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO prefs (user, muted, off) VALUES (?,?,?) "
                "ON CONFLICT(user) DO UPDATE SET muted=excluded.muted, off=excluded.off",
                (user, int(prefs.muted), json.dumps(sorted(prefs.off))),
            )

    # --- что уже присылали ---------------------------------------------------------------------------------------
    def known(self, user: str, key: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM sent WHERE user=? AND key=?", (user, key)).fetchone() is not None

    def mark(self, user: str, keys: Iterable[str], now: datetime) -> None:
        """Запомнить без отправки: это было до привязки или пока присылать было нельзя."""
        with self._lock, self._db:
            self._remember(user, keys, now)

    def _remember(self, user: str, keys: Iterable[str], now: datetime) -> None:
        at = now.astimezone(MINSK).isoformat()
        self._db.executemany("INSERT OR IGNORE INTO sent (user, key, at) VALUES (?,?,?)", [(user, k, at) for k in keys])

    def sent_today(self, user: str, now: datetime) -> int:
        with self._lock:
            return self._count(user, now.astimezone(MINSK).date().isoformat())

    def _count(self, user: str, day: str) -> int:
        row = self._db.execute("SELECT n FROM days WHERE user=? AND day=?", (user, day)).fetchone()
        return int(row[0]) if row else 0

    def claim(self, user: str, keys: list[str], now: datetime) -> bool:
        """До отправки, одной записью: занять место в пределе суток и запомнить события. Упали посередине — сообщение
        пропадёт, но второй раз не придёт."""
        day = now.astimezone(MINSK).date().isoformat()
        with self._lock, self._db:
            if self._count(user, day) >= PER_DAY:
                return False
            self._remember(user, keys, now)
            self._db.execute(
                "INSERT INTO days (user, day, n) VALUES (?,?,1) ON CONFLICT(user, day) DO UPDATE SET n=n+1", (user, day)
            )
            return True

    def release(self, user: str, keys: list[str], now: datetime) -> None:
        """Telegram точно не доставил: события снова новые, место в пределе свободно."""
        day = now.astimezone(MINSK).date().isoformat()
        with self._lock, self._db:
            self._db.executemany("DELETE FROM sent WHERE user=? AND key=?", [(user, k) for k in keys])
            self._db.execute("UPDATE days SET n=MAX(0, n-1) WHERE user=? AND day=?", (user, day))


# --- слова и кнопки настройки ------------------------------------------------------------------------------------
_WORDS = {
    "money": r"деньги|поступления|зачисления",
    "due": r"сроки|сроки платежей|срок платежа",
    "rejected": r"отказы|отказы банка|отклоненные платежи",
    "waiting": r"подписи|неподписанные|документы на подписи",
}
_SEND = r"присыла(?:й|йте|ть)"
_ABOUT = r"(?: мне)?(?: больше)?(?: сообщения| уведомления)?"
COMMANDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("off", re.compile(
        rf"(?:больше )?не {_SEND}{_ABOUT}(?: ничего)?|не пиши(?:те)?(?: мне)? первым|отпиши(?:те)? меня|отписаться"
        rf"|отписка|(?:хватит|перестань|перестаньте) {_SEND}|(?:вы|от)ключи(?:те|ть)? уведомления"
    )),
    ("on", re.compile(rf"(?:снова |опять )?{_SEND}{_ABOUT}(?: все)?|пиши(?:те)?(?: мне)? первым"
                      r"|включи(?:те|ть)? уведомления")),
    ("setup", re.compile(rf"что (?:{_SEND}|присылаешь|присылаете)|настройки? уведомлений|уведомления")),
)  # fmt: skip
KIND_COMMANDS = {k: re.compile(rf"(не )?{_SEND}{_ABOUT}(?: про| о| об)? (?:{w})") for k, w in _WORDS.items()}
SLASH = {"/stop": "off", "/off": "off", "/on": "on", "/notify": "setup"}


def command_of(message: str) -> tuple[str, str | None] | None:
    """Команда настройки: («off» | «on» | «setup», повод или None). Узнаётся только реплика целиком: «не присылай деньги
    Ковалёву» — это просьба помощнику, а не настройка."""
    words = re.sub(r"\s+", " ", message.strip().lower().replace("ё", "е")).rstrip(" .!…")
    if words.startswith("/"):
        found = SLASH.get(words.split("@", 1)[0])
        return (found, None) if found else None
    for kind, rx in KIND_COMMANDS.items():
        m = rx.fullmatch(words)
        if m:
            return ("off" if m.group(1) else "on"), kind
    return next(((name, None) for name, rx in COMMANDS if rx.fullmatch(words)), None)


def press(*parts: str) -> str:
    return ":".join(("notify", *parts))


def button(key: str, data: str, **values: Any) -> dict[str, str]:
    return {"text": say(key, **values), "callback_data": data}


# --- кто следит и пишет ------------------------------------------------------------------------------------------
class Notifier:
    """Следящая задача сервиса помощника: раз в минуту читает банк и пишет тем, кто привязал телефон."""

    def __init__(self, *, on: bool, links: LinkStore, api: TelegramApi, agent: Any, store: NotifyStore | None = None,
                 poll_s: float = POLL_S) -> None:  # fmt: skip
        self.on = on
        self.links = links
        self.api = api
        self.agent = agent  # AgentService: банк, журнал, часы, настройки
        self.clock: Clock = agent.clock
        self.settings: Settings = agent.settings
        self.poll_s = poll_s
        self._complained: set[str] = set()  # кому не доставилось: в журнале — один раз, а не раз в минуту
        self.store = store or self._open()

    def _open(self) -> NotifyStore:
        """Память следящей задачи. Не открылась — первым не пишем вовсе: без неё не выполнить ни «не дважды», ни предел
        суток. Бот и помощник от этого не зависят."""
        if self.on:
            try:
                store = NotifyStore(self.settings.service_data_dir("telegram") / DB_NAME)
                store.prune(self.clock.now())
                return store
            except (sqlite3.Error, OSError) as exc:
                log.warning("telegram: память следящей задачи не открылась (%s), первым не пишем", type(exc).__name__)
                self.on = False
        return NotifyStore()

    # --- можно ли --------------------------------------------------------------------------------------------------
    def allowed(self, client_id: str) -> bool:
        """Помощника выключил банк (стоп-кран второй ступени, выключатель клиента) — первым он тоже не пишет."""
        controls = self.agent.orchestrator.controls
        if controls.stop_level >= 2 or controls.client_off(client_id):
            return False
        return self.agent.store.assistant_on(client_id)

    def _idle(self, binding: Binding, now: datetime) -> bool:
        """Гость сутки ничего не делал: чтения следящей задачи не должны держать его в банке вечно."""
        edge = timedelta(hours=self.settings.guest_ttl_h)
        return is_guest(binding.client_id) and binding.seen_at is not None and now - binding.seen_at > edge

    # --- чтение ---------------------------------------------------------------------------------------------------
    async def _news(self, binding: Binding, kinds: Iterable[str], now: datetime) -> list[Found]:
        """Что ещё не присылали. Первое чтение — начало отсчёта: прежние деньги и отказы не новость."""
        user, watch = binding.user_label, binding.watch
        gateway = self.agent.connector.gateway(binding.access_token, channel=CHANNEL, bank=binding.bank)
        reader = Reader(ReadOnly(gateway), now, binding.linked_at or now, lambda key: self.store.known(user, key))
        found = await reader.find(kinds)
        first = {k for k in reader.read if k in HAPPENED and k not in watch.ready}
        self.store.mark(user, [f.key for f in found if f.kind in first], now)
        watch.ready |= first
        return [f for f in found if not self.store.known(user, f.key)]

    async def start_from_now(self, binding: Binding) -> None:
        """Начало отсчёта — сейчас. Банк не ответил — его снимет первое удачное чтение."""
        try:
            wanted = self.store.prefs(binding.user_label).kinds
            kinds = [k for k in wanted if k in HAPPENED and k not in binding.watch.ready]
            if kinds:
                await self._news(binding, kinds, self.clock.now())
        except Exception as exc:  # ответ человеку от этого зависеть не должен
            log.warning("telegram: начало отсчёта не снято (%s)", type(exc).__name__)

    # --- обход -----------------------------------------------------------------------------------------------------
    async def tick(self) -> int:
        """Один обход всех привязанных телефонов. Возвращает, сколько сообщений ушло."""
        sent = 0
        for chat_id, binding in self.links.targets() if self.on else ():
            now = self.clock.now()
            if quiet(now):
                break
            try:
                sent += await self._one(chat_id, binding, now)
            except Exception as exc:  # один клиент не должен останавливать остальных
                log.warning("telegram: клиент пропущен (%s)", type(exc).__name__)
        return sent

    async def _one(self, chat_id: int, binding: Binding, now: datetime) -> int:
        watch, user = binding.watch, binding.user_label
        if watch.expired or watch.blocked or not self.allowed(binding.client_id) or self._idle(binding, now):
            return 0
        kinds = self.store.prefs(user).kinds
        if not kinds or self.store.sent_today(user, now) >= PER_DAY:
            return 0
        try:
            news = await self._news(binding, kinds, now)
        except BankError as err:
            # пропуск истёк или отозван — тихо перестаём; банк не отвечает — попробуем через минуту
            watch.expired = err.code is BankErrorCode.ACCESS_DENIED
            return 0
        wanted = self.store.prefs(user).kinds  # пока читали банк, человек мог нажать «Не присылать» или отвязать чат
        news = [f for f in news if f.kind in wanted]
        if not news or not self.links.holds(chat_id, binding):
            return 0
        return await self._send(chat_id, binding, news, now)

    async def _send(self, chat_id: int, binding: Binding, news: list[Found], now: datetime) -> int:
        news = sorted(news, key=lambda f: (URGENT.index(f.kind), f.order, f.key))
        user, keys = binding.user_label, [f.key for f in news]
        last = self.store.sent_today(user, now) + 1 >= PER_DAY
        message, markup = self.compose(news, last=last)  # до записи: не собралось — событие остаётся новым
        if not self.store.claim(user, keys, now):
            return 0
        try:
            await self._deliver(chat_id, message, markup, news, last=last)
        except (TelegramError, httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as err:
            code = getattr(err, "code", None)
            if code is None or code < 500:  # точно не доставлено — скажем в следующий раз
                self.store.release(user, keys, now)
                binding.watch.blocked = code == 403  # человек остановил бота
            self._note(binding, news, sent=False, why=str(code or type(err).__name__))
            return 0
        except (httpx.HTTPError, ValueError) as err:  # ответа нет: могло и дойти, второй раз не шлём
            self._note(binding, news, sent=False, why=type(err).__name__)
            return 0
        if any(f.kind == "waiting" for f in news):  # «подпиши» в ответ — отказ со ссылкой на эту карточку или очередь
            waiting = [f for f in news if f.kind == "waiting"]
            binding.last_card_url = self._path(waiting)
        self._note(binding, news, sent=True)
        return 1

    async def _deliver(
        self, chat_id: int, message: str, markup: dict[str, Any], news: list[Found], *, last: bool
    ) -> None:
        try:
            await self.api.send_message(chat_id, message, markup)
        except TelegramError as err:
            if err.code != 400:
                raise
            # кнопку с этим адресом Telegram не принял — та же ссылка строкой
            await self.api.send_message(chat_id, *self.compose(news, last=last, button_allowed=False))

    def _note(self, binding: Binding, news: list[Found], *, sent: bool, why: str | None = None) -> None:
        """Запись в журнал: повод и документ. Имена и суммы — метками, номера чата и пропуска нет."""
        if sent:
            self._complained.discard(binding.user_label)
        elif binding.user_label in self._complained:
            return
        else:
            self._complained.add(binding.user_label)
        counts = {k: sum(f.kind == k for f in news) for k in KINDS}
        documents = [f.document_id for f in news if f.document_id]
        self.agent.journal.emit(
            trace_id="notify", session_id="notify", user=binding.user_label, actor="system", event="state",
            tool="notify", channel="telegram", bank=binding.bank, status="ok" if sent else "warning", error_code=why,
            document_id=documents[0] if len(documents) == 1 else None,
            input={"kinds": {k: n for k, n in counts.items() if n}, "documents": documents},
            result_brief=("отправлено: " if sent else "не отправлено: ") + " ".join(f.note for f in news)[:600],
        )  # fmt: skip

    # --- сообщение -------------------------------------------------------------------------------------------------
    @staticmethod
    def _document(document_id: str) -> str:
        return f"/documents/{document_id}" if DOC_ID_RE.fullmatch(document_id) else "/documents"

    def _path(self, news: list[Found]) -> str:
        """Страница банка: документ, раздел или главная, если поводы разные."""
        if len(news) == 1 and news[0].document_id:
            return self._document(news[0].document_id)
        return SECTIONS[news[0].kind] if len({f.kind for f in news}) == 1 else "/"

    def compose(
        self, news: list[Found], *, last: bool = False, button_allowed: bool = True
    ) -> tuple[str, dict[str, Any]]:
        """Текст и кнопки: одно событие — одна-две фразы, несколько — список."""
        if len(news) == 1:
            lines = [news[0].line]
        else:
            lines = [say("several"), *(say("line", text=f.line) for f in news[:MAX_LINES])]
            if len(news) > MAX_LINES:
                lines.append(say("more", count=len(news) - MAX_LINES))
        if any(f.kind == "waiting" for f in news):
            lines.append(say("sign_in_bank"))
        if last:
            lines.append(say("last_today"))
        link = self.settings.web_url + self._path(news)
        rows: list[list[dict[str, str]]] = []
        if button_allowed and button_ok(link):
            rows.append([{"text": say("open"), "url": link}])
        else:
            lines.append(say("open_link", link=link))
        rows.append([button("off_button", press("off")), button("setup_button", press("setup"))])
        return "\n".join(lines)[:MAX_LEN], {"inline_keyboard": rows}

    # --- настройка «что присылать» ------------------------------------------------------------------------------------
    def about(self, binding: Binding) -> str:
        """Одна фраза о том, что помощник пишет первым: после привязки и в ответ на /help."""
        if not self.on:
            return ""
        try:
            kinds = self.store.prefs(binding.user_label).kinds
        except sqlite3.Error as exc:
            log.warning("telegram: настройка не прочитана (%s)", type(exc).__name__)
            return ""
        return say("linked", kinds=self._names(kinds)) if kinds else say("linked_off")

    async def linked(self, binding: Binding) -> str:
        """Телефон только что привязан: что было до этой минуты — не новость."""
        if self.on:
            await self.start_from_now(binding)
        return self.about(binding)

    @staticmethod
    def _names(kinds: Iterable[str]) -> str:
        return ", ".join(say(f"kinds.{k}") for k in kinds)

    def _asked(self, binding: Binding) -> bool:
        """Помощник ждёт ответа на свой вопрос: «не присылай» — ответ ему, а не настройка."""
        session = self.agent.store.sessions.get(binding.session_id or "")
        return session is not None and session.owner == binding.client_id and session.pending is not None

    async def command(self, binding: Binding, message: str) -> Reply | None:
        """Реплика про настройку. None — это не про неё: реплику разберёт помощник."""
        found = command_of(message)
        if found is None:
            return None
        what, kind = found
        slash = message.strip().startswith("/")
        if not self.on:
            return Reply(say("disabled")) if slash else None
        muted = not self.store.prefs(binding.user_label).kinds
        if not slash and (self._asked(binding) or (what == "on" and kind is None and not muted)):
            return None
        return await self._apply(binding, what, kind)

    async def pressed(self, binding: Binding, data: str) -> Reply | None:
        """Нажата кнопка под сообщением. Кроме настройки кнопки не умеют ничего."""
        parts = data.split(":")
        if not self.on or parts[0] != "notify":
            return None
        match parts[1:]:
            case ["off" | "on" | "setup" as what]:
                return await self._apply(binding, what, None)
            case ["all", "off" | "on" as what]:
                await self._apply(binding, what, None)
                return self._setup(binding, edit=True)
            case [kind, "off" | "on" as what] if kind in KINDS:
                await self._apply(binding, what, kind)
                return self._setup(binding, edit=True)
        return None

    async def _apply(self, binding: Binding, what: str, kind: str | None) -> Reply:
        user = binding.user_label
        if what == "setup":
            return self._setup(binding)
        before = self.store.prefs(user)
        if kind is None:
            # «присылать», когда выключено всё по одному, — значит присылать всё
            off = frozenset() if what == "on" and before.off >= set(KINDS) else before.off
            after = Prefs(muted=what == "off", off=off)
        elif what == "off":
            after = Prefs(before.muted, before.off | {kind})
        else:
            after = Prefs(False, (frozenset(KINDS) if before.muted else before.off) - {kind})
        self.store.set_prefs(user, after)
        binding.watch.ready &= set(after.kinds)  # что пропустили, пока было выключено, — потом не новость
        await self.start_from_now(binding)
        self.agent.journal.emit(
            trace_id="notify", session_id="notify", user=user, actor="user", event="state", tool="notify_setup",
            channel="telegram", bank=binding.bank, input={"kinds": list(after.kinds)},
            result_brief="что присылать: " + (", ".join(after.kinds) or "ничего"),
        )  # fmt: skip
        if kind is not None:
            return self._setup(binding)
        if what == "off":
            return Reply(say("off"), {"inline_keyboard": [[button("on_button", press("on"))]]})
        keys = {"inline_keyboard": [[button("off_button", press("off")), button("setup_button", press("setup"))]]}
        return Reply(say("on", kinds=self._names(after.kinds)), keys)

    def _setup(self, binding: Binding, *, edit: bool = False) -> Reply:
        kinds = self.store.prefs(binding.user_label).kinds
        lines = [say("setup")]
        lines += [say("setup_row", kind=say(f"kinds.{k}"), state=say("state_on" if k in kinds else "state_off"))
                  for k in KINDS]  # fmt: skip
        lines.append(say("setup_rules", quiet_from=f"{QUIET_FROM:%H:%M}", quiet_to=f"{QUIET_TO:%H:%M}", limit=PER_DAY))
        rows = [
            [button("kind_off_button" if k in kinds else "kind_on_button", press(k, "off" if k in kinds else "on"),
                    short=say(f"short.{k}"))]
            for k in KINDS
        ]  # fmt: skip
        rows.append([button("all_off_button", press("all", "off")) if kinds
                     else button("all_on_button", press("all", "on"))])  # fmt: skip
        return Reply("\n".join(lines), {"inline_keyboard": rows}, edit=edit)

    # --- фоном -----------------------------------------------------------------------------------------------------
    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # следящая задача не падает: бот и помощник от неё не зависят
                log.warning("telegram: обход не удался (%s)", type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self.poll_s)
