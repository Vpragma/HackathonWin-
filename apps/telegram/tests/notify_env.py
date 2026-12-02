"""Стенд для тестов «помощник пишет первым»: настоящие бот, следящая задача, журнал и банк в памяти; Telegram —
записанные ответы Bot API. Сети, модели и FastAPI здесь нет, поэтому тест занимает миллисекунды. Целый сервис — в
тестах с пометкой «сервис целиком» и в test_notify_banks.py.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from apps.agent.admin.controls import Controls
from apps.agent.core.sessions import Store
from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank
from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.memory import MemoryBank
from apps.agent.obs.journal import Journal
from apps.agent.privacy.labeler import user_label
from apps.common.bank import BankErrorCode, DocStatus, Document, Invoice, Obligation, RejectReason, StatusChange
from apps.common.bank import Transaction as Row
from apps.common.clock import FixedClock
from apps.common.money import Currency, normalize_spaces
from apps.common.settings import load_settings
from apps.telegram import notify as n
from apps.telegram.bot import Bot, Handler, TelegramApi
from apps.telegram.links import Binding, LinkStore
from apps.telegram.router import bank_actions_for
from apps.telegram.tests.test_bot import CHAT, TOKEN, FakeTelegram

NOW = "2026-11-25T10:00:00+03:00"  # среда
SITE = "https://bank.example"
OPEN = "Открыть в банке: http://localhost:5173"


RANDOM_FIELDS = ("event_id", "parent_id", "ts", "seq", "hash", "prev_hash")


def journal_text(path: Path) -> str:
    """Журнал без служебных номеров и отпечатков: цифры в них случайны, искать среди них суммы и номера нельзя."""
    from apps.common import crypto  # журнал зашифрован при хранении

    rows = [json.loads(line) for line in crypto.read_text(path).splitlines() if line.strip()]
    kept = [{k: v for k, v in row.items() if k not in RANDOM_FIELDS} for row in rows]
    return normalize_spaces(json.dumps(kept, ensure_ascii=False))


class Env:
    def __init__(self, tmp_path: Path, *, on: bool = True, bank: MemoryBank | None = None,
                 clock: FixedClock | None = None, **settings: Any) -> None:  # fmt: skip
        self.tmp_path = tmp_path
        self.clock = clock or FixedClock(NOW)
        self.bank = bank or build_demo_bank(self.clock)
        self.settings = load_settings(**{"AGENT_BANK_ADAPTER": "memory", "HW_DATA_DIR": str(tmp_path), **settings})
        self.journal = Journal(tmp_path / "journal", clock=self.clock)
        self.controls = Controls()
        self.agent = SimpleNamespace(
            settings=self.settings, clock=self.clock, journal=self.journal, store=Store(),
            connector=BankConnector(self.settings, memory_bank=self.bank, clock=self.clock),
            orchestrator=SimpleNamespace(controls=self.controls),
        )  # fmt: skip
        self.links = LinkStore()
        self.tg = FakeTelegram()
        api = TelegramApi(TOKEN, transport=httpx.MockTransport(self.tg.handler))
        self.notifier = n.Notifier(on=on, links=self.links, api=api, agent=self.agent)
        app: Any = SimpleNamespace(state=SimpleNamespace(agent=self.agent))
        self.said: list[str] = []  # реплики, которые дошли до помощника
        handler = Handler(self.links, self._chat, web_url=self.settings.web_url, names={}, clock=self.clock.now,
                          bank=bank_actions_for(app), notify=self.notifier, journal=self.journal)  # fmt: skip
        self.bot = Bot(api, handler)
        self.token = self.bank.login(MAIN).access_token
        self.token2 = self.bank.login(SECOND).access_token

    async def _chat(self, token: str, message: str, session_id: str | None) -> tuple[int, Any]:
        self.said.append(message)
        return 200, {"kind": "answer", "summary": "ответ помощника", "session_id": session_id}

    @property
    def data(self) -> Any:
        """Клиент банка, чей телефон привязан."""
        return self.bank.clients[MAIN]

    # --- бот и следящая задача ---
    def link(self, chat: int = CHAT, token: str | None = None, client: str = MAIN) -> str:
        who = self.bank.clients[client].profile
        binding = Binding(client, user_label(client), who.short_name, token or self.token)
        code, _ = self.links.issue(binding, self.clock.now())
        return self.say(f"/start {code}", chat=chat)[0]

    def link_second(self, chat: int) -> str:
        return self.link(chat, self.token2, SECOND)

    def binding(self, chat: int = CHAT) -> Binding:
        found = self.links.get(chat, chat)
        assert found is not None
        return found

    def kinds(self) -> tuple[str, ...]:
        return self.notifier.store.prefs(user_label(MAIN)).kinds

    def tick(self) -> list[str]:
        """Один обход; тексты, которые ушли привязанному чату (пробелы — обычные)."""
        return [text for chat, text in self.tick_all() if chat == CHAT]

    def tick_all(self) -> list[tuple[int, str]]:
        before = len(self.tg.sent)
        asyncio.run(self.notifier.tick())
        return [(m["chat_id"], normalize_spaces(m["text"])) for m in self.tg.sent[before:]]

    def poll(self, chat: int = CHAT) -> list[str]:
        before = len(self.tg.sent)
        asyncio.run(self.bot.poll_once(timeout=0))
        return [normalize_spaces(m["text"]) for m in self.tg.sent[before:] if m["chat_id"] == chat]

    def say(self, *messages: str, chat: int = CHAT) -> list[str]:
        for m in messages:
            self.tg.say(chat, m)
        return self.poll(chat)

    def press(self, data: str, **kw: Any) -> list[str]:
        self.tg.press(CHAT, data, **kw)
        return self.poll()

    def keys(self) -> list[dict[str, str]]:
        """Кнопки под последним сообщением — подряд."""
        return [b for row in (self.tg.markups[-1] or {}).get("inline_keyboard", []) for b in row]

    def key(self, text: str) -> str:
        return next(b["callback_data"] for b in self.keys() if b["text"] == text)

    def journal_text(self) -> str:
        return journal_text(self.tmp_path / "journal" / "journal.jsonl")

    def public(self) -> None:
        """Адрес банка — настоящий сайт, а не свой компьютер."""
        self.notifier.settings = self.settings.model_copy(update={"web_url_raw": SITE + "/"})

    def restarted(self) -> Env:
        """Сервис перезапустили: банк, часы и каталог данных прежние, память — новая (привязок в ней нет)."""
        self.notifier.store.close()
        return Env(self.tmp_path, bank=self.bank, clock=self.clock)

    # --- что случилось в банке ---
    def no_drafts(self, *keep: str) -> None:
        """Убрать исходные черновики: назавтра они «ждут подписи второй день» и мешают проверять остальное."""
        for doc_id in ("doc_draft1", "doc_draft2"):
            if doc_id not in keep:
                self.data.documents.pop(doc_id, None)

    def money(self, amount: str = "1250.00", name: str = "ООО «Тихий двор»", client: str = MAIN, **over: Any) -> None:
        rows = self.bank.clients[client].transactions
        account = "acc_byn" if client == MAIN else "acc2_byn"
        rows.append(Row(**{
            "id": f"tx_test_{len(rows)}", "account_id": account, "booked_at": self.clock.now(), "direction": "credit",
            "amount": Decimal(amount), "currency": Currency.BYN, "counterparty_name": name,
            "purpose": "Оплата по договору № 5", "category": "customer", **over,
        }))  # fmt: skip

    def obligation(self, days: int, **over: Any) -> None:
        oid = f"obl_test_{len(self.data.obligations)}"
        due = self.clock.today() + timedelta(days=days)
        self.data.obligations[oid] = Obligation(**{
            "id": oid, "kind": "tax", "title": "Подоходный налог с зарплаты работников за ноябрь",
            "amount": Decimal("325.00"), "due_date": due, "recipient_id": "cp_imns", **over,
        })  # fmt: skip

    def invoice(self, days: int, **over: Any) -> None:
        iid = f"inv_test_{len(self.data.invoices)}"
        today = self.clock.today()
        self.data.invoices[iid] = Invoice(**{
            "id": iid, "direction": "incoming", "number": "2051", "issued_at": today - timedelta(days=5),
            "due_date": today + timedelta(days=days), "counterparty_id": "cp_belmebel", "amount": Decimal("1840.00"),
            "description": "Плиты ЛДСП", **over,
        })  # fmt: skip

    def reject(self, doc_id: str = "doc_draft1", code: str = "INVALID_REQUISITES", **details: Any) -> Document:
        doc = self.data.documents[doc_id]
        doc.status = DocStatus.REJECTED
        doc.status_history.append(StatusChange(status=DocStatus.REJECTED, at=self.clock.now()))
        doc.reject_reason = RejectReason(code=BankErrorCode(code), bank_message="Позвоните по номеру в сообщении",
                                         details=details or {"reason": "closed_account"})  # fmt: skip
        return doc
