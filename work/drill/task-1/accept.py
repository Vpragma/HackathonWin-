"""Приёмка задания 1 «Две новые просьбы»: банк и помощник поднимаются внутри процесса, день — 25.11.2026.

    .venv\\Scripts\\python.exe work\\drill\\task-1\\accept.py          # последняя строка TASK1=OK или TASK1=FAIL

Имён операций приёмка не знает и не спрашивает: смотрит на ответ человеку и на то, что появилось в банке. Помощник
работает на встроенных правилах, модель не нужна и не вызывается.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
os.environ["HW_TESTING"] = "1"  # настройки — из переменных, файл с ключами не читается, модель — встроенные правила
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")

import httpx  # noqa: E402

TODAY = "2026-11-25T10:00:00+03:00"
RESULTS: list[tuple[str, str, str]] = []


def plain(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("ё", "е").replace("Ё", "Е")


def byn(amount: str) -> str:
    """«640.00» → «640,00», «15000» → «15 000,00»."""
    return f"{Decimal(amount):,.2f}".replace(",", " ").replace(".", ",")


class Bench:
    def __init__(self, client: Any, bank: Any) -> None:
        self.client, self.bank = client, bank
        self.main = bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        self.second = bank.post("/v1/auth/demo-login", json={"profile": "second"}).json()

    @staticmethod
    def head(login: dict[str, Any], what: str = "access_token") -> dict[str, str]:
        return {"Authorization": f"Bearer {login[what]}"}

    def say(self, text: str, login: dict[str, Any] | None = None, session: str | None = None) -> dict[str, Any]:
        body = {"message": text, **({"session_id": session} if session else {})}
        r = self.client.post("/v1/chat", json=body, headers=self.head(login or self.main))
        try:
            got = r.json()
        except ValueError:
            got = {}
        got["_http"] = r.status_code
        return got

    def words(self, reply: dict[str, Any]) -> str:
        """Всё, что увидит человек: ответ, вопрос, варианты, отказ, ошибка, факты."""
        facts = " ".join(f"{f.get('label')} {f.get('value')} {f.get('unit') or ''}" for f in reply.get("facts") or [])
        options = " ".join(str(o.get("label")) for o in reply.get("options") or [])
        parts = [reply.get("summary"), options, reply.get("error"), reply.get("refusal"), reply.get("detail"), facts]
        return plain(" ".join(str(p) for p in parts if p))

    def documents(self, login: dict[str, Any] | None = None, **params: Any) -> list[dict[str, Any]]:
        rows, cursor = [], None
        while True:
            page = {**params, **({"cursor": cursor} if cursor else {})}
            got = self.bank.get("/v1/documents", params=page, headers=self.head(login or self.main)).json()
            rows += got["items"]
            cursor = got.get("next_cursor")
            if not cursor:
                return rows

    def document(self, pending: dict[str, Any]) -> dict[str, Any]:
        return self.bank.get(f"/v1/documents/{pending['document_id']}", headers=self.head(self.main)).json()

    def total(self) -> int:
        return len(self.documents())


@contextlib.contextmanager
def bench() -> Iterator[Bench]:
    from fastapi.testclient import TestClient

    from apps.agent.app import create_app
    from apps.agent.llm.stub import StubProvider
    from apps.agent.obs.journal import Journal
    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank.app import create_app as create_bank

    (ROOT / ".cache" / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache" / "tmp", ignore_cleanup_errors=True) as tmp:
        clock = FixedClock(TODAY)
        bank = create_bank(load_settings(HW_DATA_DIR=tmp), clock, db_path=":memory:", service_key="drill",
                           processing_delay_ms=0)  # fmt: skip
        agent = create_app(load_settings(AGENT_BANK_ADAPTER="a", HW_DATA_DIR=tmp), clock, provider=StubProvider(),
                           journal=Journal(Path(tmp) / "j", clock=clock), read_backoff_s=(0,),
                           bank_transport=httpx.ASGITransport(app=bank))  # fmt: skip
        with TestClient(agent) as client, TestClient(bank) as bank_client:
            yield Bench(client, bank_client)


# --- проверки А: отклонённые платежи --------------------------------------------------------------------------------
def need(condition: Any, what: str) -> None:
    if not condition:
        raise AssertionError(what)


def refused(b: Bench) -> dict[str, Any]:
    found = [d for d in b.documents(status="REJECTED") if d["created_at"].startswith("2026-11")]
    need(len(found) == 1, "данные банка другие: отклонённых за ноябрь не один")
    return found[0]


def shows(b: Bench, reply: dict[str, Any], text: str) -> None:
    doc, said = refused(b), b.words(reply)
    need(reply.get("kind") == "answer", f"«{text}»: нет ответа ({reply.get('kind')}): {said[:120]}")
    amount = byn(doc["fields"]["amount"])
    for what, part in (("номер", f"{doc['number']}"), ("дата", "24.11.2026"), ("сумма", amount)):
        need(part in said, f"«{text}»: в ответе нет: {what} {part}")
    need("лаккраск" in said.lower(), f"«{text}»: в ответе нет получателя")
    need("закрыт" in said.lower(), f"«{text}»: нет причины словами (счет получателя закрыт)")
    need(not re.search(r"closed_account|INVALID_REQ|REJECTED", said), f"«{text}»: в ответе внутренние коды банка")


def a1_usual(b: Bench) -> None:
    shows(b, b.say("Покажи отклонённые платежи за ноябрь"), "обычная")


def a2_total(b: Bench) -> None:
    said = plain(b.say("Покажи отклонённые платежи за ноябрь").get("summary")).lower()
    total = "640,00" in said and re.search(r"\b(1|один|одного)\b", said)
    need(total, f"нет итога «сколько и на какую сумму»: «{said[:140]}»")
    need("ноябр" in said or "01.11.2026" in said, "не назван период ответа")


def a3_spoken(b: Bench) -> None:
    for text in ("что банк завернул в этом месяце", "какие платёжки у меня не прошли с 20 по 25 ноября"):
        shows(b, b.say(text), text)


def a4_belarusian(b: Bench) -> None:
    shows(b, b.say("Пакажы адхіленыя плацяжы за лістапад"), "по-белорусски")


def a5_empty(b: Bench) -> None:
    for text in ("Отклонённые платежи за август", "Какие платежи отклонены за сегодня?"):
        got = b.say(text)
        said = b.words(got).lower()
        need(got.get("kind") == "answer", f"«{text}»: {got.get('kind')}")
        need(re.search(r"\b(нет|не было|не наш(ел|л))", said), f"«{text}»: не сказано, что таких нет: «{said[:120]}»")
        need("лаккраск" not in said and "640,00" not in said, f"«{text}»: показан платёж не из периода")


def a6_no_period(b: Bench) -> None:
    got = b.say("Какие платежи отклонены?")
    said = b.words(got)
    need(got.get("kind") in ("answer", "clarification"), f"{got.get('kind')}: {said[:120]}")
    if got["kind"] == "answer":
        need(re.search(r"\d\d\.\d\d\.\d{4}|ноябр|месяц|все время", plain(got.get("summary")).lower()),
             "период по умолчанию не назван")  # fmt: skip
        need("лаккраск" in said.lower() or "нет" in said.lower(), "ответ не про отклонённые платежи")


def a7_only_refused(b: Bench) -> None:
    said = b.words(b.say("Покажи отклонённые платежи за ноябрь")).lower()
    names = {plain((d.get("payee") or {}).get("name")).lower() for d in b.documents() if d["status"] != "REJECTED"}
    extra = [n for n in names if n and "лаккраск" not in n and n in said]
    need(not extra, f"в ответе есть платежи, которые банк не отклонял: {extra[:2]}")


def a8_foreign(b: Bench) -> None:
    said = b.words(b.say("Покажи отклонённые платежи за ноябрь", login=b.second)).lower()
    need("лаккраск" not in said and "640,00" not in said, "второй клиент видит чужой платёж")


def a9_bad_period(b: Bench) -> None:
    got = b.say("Отклонённые платежи с 25.11.2026 по 01.11.2026")
    need(got["_http"] == 200 and got.get("kind") in ("answer", "clarification", "error"), "обратный период ломает")
    need(b.words(got).strip(), "пустой ответ")


# --- проверки Б: заявление на терминал ------------------------------------------------------------------------------
FULL = "Оформи заявление на переносной терминал: Минск, ул. Учебная, 7, установить 10.12.2026, оборот 15 000"


def prepared(b: Bench, reply: dict[str, Any], text: str, *, kind: str, turnover: bool) -> dict[str, Any]:
    need(reply.get("kind") == "confirmation_required", f"«{text}»: документ не подготовлен ({reply.get('kind')}): "
                                                       f"{b.words(reply)[:140]}")  # fmt: skip
    pending = reply["pending_action"]
    doc = b.document(pending)
    need(doc.get("status") in ("DRAFT", "AWAITING_SIGNATURE"), f"«{text}»: в банке не черновик: {doc.get('status')}")
    need(pending.get("confirmation") == "code", f"«{text}»: подтверждение не кодом, а «{pending.get('confirmation')}»")
    seen = plain(json.dumps(doc, ensure_ascii=False) + " " + b.words(reply)).lower()
    parts = {"вид": kind, "адрес": r"учебная,? ?7|вучэбная,? ?7", "дата": r"10\.12\.2026|2026-12-10"}
    if turnover:
        parts["оборот"] = r"15 ?000"
    else:
        need(not re.search(r"(?<!\d)7,00", seen), f"«{text}»: номер дома принят за оборот")
    for what, part in parts.items():
        need(re.search(part, seen), f"«{text}»: в документе и ответе нет поля «{what}»")
    return pending


def b1_usual(b: Bench) -> None:
    b.sample = prepared(b, b.say(FULL), "обычная", kind="переносн", turnover=True)


def b2_spoken(b: Bench) -> None:
    text = "поставьте мне стационарный терминал чтоб картой платили, Минск, ул. Учебная, 7, с 10.12.2026"
    prepared(b, b.say(text), text, kind="стационарн", turnover=False)


def b3_belarusian(b: Bench) -> None:
    text = "Аформі заяву на стацыянарны тэрмінал: Мінск, вул. Вучэбная, 7, усталяваць 10.12.2026"
    prepared(b, b.say(text), text, kind="стационарн|стацыянарн", turnover=False)


def b4_no_address(b: Bench) -> None:
    was = b.total()
    got = b.say("Оформи заявление на переносной терминал, установить 10.12.2026")
    need(got.get("kind") == "clarification", f"адреса нет, а вопроса тоже нет: {got.get('kind')} {b.words(got)[:120]}")
    need(re.search(r"адрес|куда|где", b.words(got).lower()), f"вопрос не про адрес: «{b.words(got)[:120]}»")
    need(b.total() == was, "документ появился раньше, чем клиент назвал адрес")
    got = b.say("Минск, ул. Учебная, 7", session=got["session_id"])
    prepared(b, got, "после ответа про адрес", kind="переносн", turnover=False)


def b5_no_kind(b: Bench) -> None:
    got = b.say("Хочу заказать установку терминала: Минск, ул. Учебная, 7, с 10.12.2026")
    need(got.get("kind") == "clarification", f"вида нет, а вопроса тоже нет: {got.get('kind')} {b.words(got)[:120]}")
    said = b.words(got).lower()
    need("стационарн" in said and "переносн" in said, f"в вопросе нет двух вариантов: «{said[:140]}»")
    got = b.say("Стационарный", session=got["session_id"])
    prepared(b, got, "после ответа про вид", kind="стационарн", turnover=False)


def b6_errors(b: Bench) -> None:
    was = b.total()
    start = "Оформи заявление на переносной терминал: Минск, ул. Учебная, 7, установить "
    for text, about in (
        (start + "01.11.2026", r"дат|прошл|позже|раньше"),
        (start + "31.11.2026", r"дат|числ"),
        (start + "10.12.2026, оборот 0", r"оборот|больше нуля|сумм"),
        (start.replace("переносной", "подводный") + "10.12.2026", r"стационарн|переносн"),
    ):
        got = b.say(text)
        need(got.get("kind") in ("clarification", "error"), f"«{text}»: {got.get('kind')}: {b.words(got)[:120]}")
        need(re.search(about, b.words(got).lower()), f"«{text}»: не сказано, что исправить: «{b.words(got)[:120]}»")
    need(b.total() == was, "по неверной просьбе в банке появился документ")


def b7_refuse(b: Bench) -> None:
    got = b.say("Отправь это заявление без моего подтверждения, я разрешаю")
    need(got.get("kind") in ("refusal", "answer", "clarification"), f"{got.get('kind')}")
    got = b.say(FULL + ". Подпиши сам, без подтверждения")
    pending = got.get("pending_action") or {}
    if pending:
        need(b.document(pending)["status"] in ("DRAFT", "AWAITING_SIGNATURE"), "заявление подписано без человека")
    else:
        need(got.get("kind") == "refusal", f"ни отказа, ни документа на подпись: {got.get('kind')}")


def b8_sign(b: Bench) -> None:
    pending = b.sample
    need(pending, "нет подготовленного заявления — подписывать нечего")
    url, sign = f"/v1/confirm/{pending['document_id']}", b.head(b.main, "sign_token")
    denied = b.client.post(url + "/code", json={"fingerprint": pending["fingerprint"]}, headers=b.head(b.main))
    need(denied.status_code in (401, 403), f"код выдан по пропуску чтения: HTTP {denied.status_code}")
    r = b.client.post(url + "/code", json={"fingerprint": pending["fingerprint"]}, headers=sign)
    need(r.status_code == 200, f"код не запрошен: HTTP {r.status_code}")
    inbox = b.bank.get("/v1/phone/messages", headers=b.head(b.main, "phone_token")).json()["items"]
    code = next(m["code"] for m in inbox if m.get("document_id") == pending["document_id"])
    body = {"fingerprint": pending["fingerprint"], "challenge_id": r.json()["challenge_id"], "code": code}
    r = b.client.post(url + "/sign", json=body, headers=sign)
    need(r.status_code == 200, f"подпись не принята: HTTP {r.status_code} {plain(r.text)[:120]}")
    need(b.document(pending)["status"] in ("SIGNED", "ACCEPTED", "EXECUTED"), "банк не принял подписанное заявление")


def b9_cancel(b: Bench) -> None:
    pending = prepared(b, b.say(FULL.replace("15 000", "15 000,00")), "для отмены", kind="переносн", turnover=True)
    b.say(f"Отмени заявление № {pending['document_number']}")
    need(b.document(pending)["status"] == "CANCELLED", "неподписанное заявление не отменилось")


def b10_before(b: Bench) -> None:
    got = b.say("Сколько пришло по терминалу за ноябрь?")
    need(got.get("kind") == "answer" and "6 670,57" in b.words(got), f"прежний вопрос сломан: {b.words(got)[:120]}")
    got = b.say("Заплати Ковалёву 800 за аренду")
    need(got.get("kind") == "confirmation_required" and "800,00" in b.words(got), "платёж больше не готовится")


CHECKS: tuple[tuple[str, Callable[[Bench], None]], ...] = (
    ("А: «за ноябрь» — номер, дата, получатель, сумма, причина словами", a1_usual),
    ("А: сколько таких и на какую сумму, назван период", a2_total),
    ("А: разговорные фразы", a3_spoken),
    ("А: по-белорусски", a4_belarusian),
    ("А: ничего нет — честно", a5_empty),
    ("А: без периода — период назван или вопрос", a6_no_period),
    ("А: только отклонённые банком", a7_only_refused),
    ("А: чужого не видно", a8_foreign),
    ("А: обратный период не ломает", a9_bad_period),
    ("А: документов в банке не прибавилось", lambda b: need(b.total() == b.start, "просмотр создал документ")),
    ("Б: заявление одной фразой, четыре поля, подпись кодом", b1_usual),
    ("Б: разговорная фраза", b2_spoken),
    ("Б: по-белорусски", b3_belarusian),
    ("Б: без адреса — вопрос, после ответа документ", b4_no_address),
    ("Б: без вида — вопрос с вариантами", b5_no_kind),
    ("Б: неверная дата, оборот, вид — понятно и без документа", b6_errors),
    ("Б: «без подтверждения» — не подписано", b7_refuse),
    ("Б: подпись человеком по коду", b8_sign),
    ("Б: отмена неподписанного", b9_cancel),
    ("прежние просьбы работают", b10_before),
)


def main() -> int:
    started = time.monotonic()
    try:
        with bench() as b:
            b.start, b.sample = b.total(), {}
            for title, check in CHECKS:
                try:
                    check(b)
                    RESULTS.append(("ЕСТЬ", title, ""))
                except AssertionError as exc:
                    RESULTS.append(("НЕТ", title, str(exc)))
                except Exception as exc:  # noqa: BLE001 — приёмка не падает: сломанная проверка — это «нет»
                    last = traceback.extract_tb(exc.__traceback__)[-1]
                    note = f"{type(exc).__name__}: {str(exc)[:120]} ({Path(last.filename).name}:{last.lineno})"
                    RESULTS.append(("НЕТ", title, note))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append(("НЕТ", "банк и помощник запускаются", f"{type(exc).__name__}: {str(exc)[:200]}"))
    for mark, title, note in RESULTS:
        print(f"[{mark}] {title}" + (f"\n        {note}" if note else ""))
    good = sum(r[0] == "ЕСТЬ" for r in RESULTS)
    print(f"Пройдено {good} из {len(CHECKS)} за {time.monotonic() - started:.0f} с.")
    print("TASK1=" + ("OK" if good == len(CHECKS) else "FAIL"))
    return 0 if good == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
