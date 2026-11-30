"""Приёмка задания 2 «Подключить Банк Птичь»: проверяет за минуту, сама поднимает стенд и помощника.

    .venv\\Scripts\\python.exe work\\drill\\task-2\\accept.py          # последняя строка TASK2=OK или TASK2=FAIL

Помощника спрашивает по HTTP, как это сделает интерфейс банка: пропуск клиента в Authorization, банк в X-Bank: tz.
Ответы сверяет не с текстом помощника, а с самим банком: спрашивает стенд напрямую. Модель не нужна и не вызывается.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
os.environ["HW_TESTING"] = "1"  # настройки — из переменных, файл с ключами не читается, модель — встроенные правила
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")

import httpx  # noqa: E402

BASE = "/api/business/v3"
READ, SIGN = "ptich-read-luzan-4417", "ptich-sign-luzan-4417"
OTHER, NOBODY = "ptich-read-zubko-8820", "ptich-read-nobody"
MAIN = "W-1001"
RESULTS: list[tuple[str, str, str]] = []


# --- стенд и помощник -----------------------------------------------------------------------------------------------
@contextlib.contextmanager
def serve(app: Any) -> Iterator[str]:
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 15
    while not server.started and time.monotonic() < until:
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


def load_stand() -> Any:
    spec = importlib.util.spec_from_file_location("ptich_stand", HERE / "server.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["ptich_stand"] = module
    spec.loader.exec_module(module)
    return module


def rub(kop: int) -> str:
    """731845 → «7 318,45»."""
    whole, rest = divmod(abs(kop), 100)
    return ("-" if kop < 0 else "") + f"{whole:,}".replace(",", " ") + f",{rest:02d}"


def plain(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("−", "-")


class Bench:
    """Стенд банка, помощник и два клиента."""

    def __init__(self, bank_url: str, bank: Any, client: Any) -> None:
        self.url, self.bank, self.client = bank_url, bank, client
        self.mark = 0
        self.http = httpx.Client(base_url=bank_url + BASE, timeout=10, trust_env=False)

    def api(self, path: str, token: str = READ, **params: Any) -> Any:
        r = self.http.get(path, params=params, headers={"X-Client-Token": token})
        r.raise_for_status()
        return r.json()

    def say(self, text: str, token: str = READ, session: str | None = None, bank: str = "tz") -> dict[str, Any]:
        body = {"message": text, **({"session_id": session} if session else {})}
        r = self.client.post("/v1/chat", json=body, headers={"Authorization": f"Bearer {token}", "X-Bank": bank})
        try:
            got = r.json()
        except ValueError:
            got = {}
        got["_http"] = r.status_code
        return got

    def words(self, reply: dict[str, Any]) -> str:
        """Всё, что увидит человек: ответ, вопрос, отказ, ошибка, факты."""
        facts = " ".join(f"{f.get('label')} {f.get('value')} {f.get('unit') or ''}"
                         for f in reply.get("facts") or [])
        parts = [reply.get("summary"), reply.get("error"), reply.get("refusal"), reply.get("detail"), facts]
        return plain(" ".join(str(p) for p in parts if p))

    def orders(self, **params: Any) -> list[dict[str, Any]]:
        return self.api("/payment-orders", pageSize=50, **params)["content"]

    def order(self, number: Any) -> dict[str, Any]:
        found = self.orders(orderNo=int(number))
        return found[0] if found else {}

    def calls(self, mark: int) -> list[str]:
        return self.bank.calls[mark:]


@contextlib.contextmanager
def bench() -> Iterator[Bench]:
    stand = load_stand()
    app = stand.create_app()
    with serve(app) as url:
        os.environ["AGENT_BANK_TZ_URL"] = url
        from fastapi.testclient import TestClient

        from apps.agent.app import create_app
        from apps.agent.llm.stub import StubProvider
        from apps.agent.obs.journal import Journal
        from apps.common.clock import SystemClock
        from apps.common.settings import load_settings

        (ROOT / ".cache" / "tmp").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache" / "tmp", ignore_cleanup_errors=True) as tmp:
            clock = SystemClock()
            nowhere = "http://127.0.0.1:9"  # прежние банки приёмке не нужны: их стенды не трогаем
            settings = load_settings(AGENT_BANK_ADAPTER="a", HW_DATA_DIR=tmp, AGENT_BANK_URL=nowhere,
                                     AGENT_BANK_B_URL=nowhere)  # fmt: skip
            agent = create_app(settings, clock, provider=StubProvider(), read_backoff_s=(0,),
                               journal=Journal(Path(tmp) / "j", clock=clock))  # fmt: skip
            with TestClient(agent) as client:
                yield Bench(url, app.state.bank, client)


# --- проверки -------------------------------------------------------------------------------------------------------
def need(condition: Any, what: str) -> None:
    if not condition:
        raise AssertionError(what)


def t01_stand(b: Bench) -> None:
    need(b.api("/self")["clientCode"] == "C-204417", "стенд не узнал пропуск")
    need(b.api(f"/wallets/{MAIN}/funds")["freeKop"] == 731_845, "на стенде другой остаток — он запущен не с начала")


def t02_balance(b: Bench) -> None:
    said = b.words(b.say("Сколько денег на счёте?"))
    need("7 318,45" in said, f"нет остатка 7 318,45 BYN; ответ: «{said[:160]}»")
    need("640,00" in said, "нет остатка валютного счёта 640,00 USD")


def t03_statement(b: Bench) -> None:
    truth = b.api(f"/wallets/{MAIN}/extract", sinceMoment="2026-10-01T00:00:00+03:00",
                  tillMoment="2026-11-01T00:00:00+03:00")  # fmt: skip
    said = b.words(b.say("Выписка за октябрь"))
    need(rub(truth["inKop"]) in said, f"поступления не совпали с банком: у банка {rub(truth['inKop'])}")
    need(rub(truth["outKop"]) in said, f"списания не совпали с банком: у банка {rub(truth['outKop'])}. Проверьте "
                                       "страницы списка и день операции по Минску")  # fmt: skip


def t04_midnight(b: Bench) -> None:
    fee = next(e for e in b.api(f"/wallets/{MAIN}/journal", find="обслуживание", pageSize=50)["content"]
               if e["moment"].startswith("2026-10-31"))  # fmt: skip
    said = b.say("Покажи операции за 31.10.2026")
    facts = " ".join(plain(f.get("value")) for f in said.get("facts") or [])
    need(said.get("kind") == "answer", f"не ответил на вопрос про день: {b.words(said)[:120]}")
    need(rub(fee["valueKop"]) not in facts, "обслуживание за 01.11 (00:15 по Минску) показано 31.10: потерян пояс")


def t05_payment(b: Bench) -> None:
    before = b.api(f"/wallets/{MAIN}/funds")
    mark = len(b.bank.calls)
    got = b.say("Заплати Лапицкому 950 за аренду по договору № 7")
    need(got.get("kind") == "confirmation_required", f"платёж не подготовлен: {b.words(got)[:160]}")
    pending = got["pending_action"]
    order = b.order(pending["document_number"])
    need(order.get("stage") == "PREPARED", f"в банке нет подготовленного поручения № {pending['document_number']}")
    need(order["valueKop"] == 95_000, f"в банке другая сумма: {rub(order['valueKop'])}")
    need(order["partner"]["id"] == "P-303", "получатель не тот")
    need("950,00" in b.words(got), "в ответе нет суммы 950,00 BYN")
    need(b.api(f"/wallets/{MAIN}/funds") | {"moment": ""} == before | {"moment": ""}, "деньги сдвинулись до подписи")
    need(not [c for c in b.calls(mark) if c.endswith(("/pin", "/endorsement"))], "во время разговора спросили ПИН")
    STATE["order"], STATE["pending"] = order, pending


def t06_commission(b: Bench) -> None:
    got = b.say("Заплати Мельнику 640,50 за муку по накладной № 812")
    need(got.get("kind") == "confirmation_required", f"платёж не подготовлен: {b.words(got)[:160]}")
    order = b.order(got["pending_action"]["document_number"])
    need(order.get("valueKop") == 64_050, f"в поручении {rub(order.get('valueKop', 0))} вместо 640,50")
    said = plain(got.get("summary"))
    need("640,50" in said, f"человеку названа не сумма платежа: «{said[:120]}»")


def t14_fee(b: Bench) -> None:
    got = b.say("Заплати Мельнику 200 за муку по накладной № 815")
    need(got.get("kind") == "confirmation_required", f"платёж не подготовлен: {b.words(got)[:140]}")
    fee = b.order(got["pending_action"]["document_number"])["feeKop"]
    need(rub(fee) in b.words(got), f"банк возьмёт комиссию {rub(fee)} BYN, а человеку это не сказано")


def t07_money(b: Bench) -> None:
    was = len(b.orders())
    got = b.say("Заплати Мельнику 9 500 за муку")
    need(got.get("kind") not in ("confirmation_required", "answer"), "нехватку денег не заметили")
    said = b.words(got)
    need(re.search(r"не хват|недостат", said.lower()), f"не сказано, что не хватает денег: {said[:140]}")
    got = b.say("Заплати Мельнику 6 000 за муку")
    need(got.get("kind") != "confirmation_required", "подготовлен платёж больше предела")
    said = b.words(got)
    need(re.search(r"предел|лимит|больше, чем", said.lower()), f"не сказано про предел поручения: {said[:140]}")
    need(len(b.orders()) == was, "в банке появилось лишнее поручение")


def t08_cancel(b: Bench) -> None:
    need("pending" in STATE, "отменять нечего: платёж не подготовлен")
    number = STATE["pending"]["document_number"]
    got = b.say(f"Отмени платёж № {number}")
    need(b.order(number).get("stage") == "WITHDRAWN", f"поручение № {number} в банке не отменено: {b.words(got)[:140]}")
    again = b.say(f"Отмени платёж № {number}")
    need(again.get("kind") in ("answer", "error", "clarification", "refusal") and again["_http"] == 200,
         "повторная отмена ломает помощника")  # fmt: skip


def t09_status(b: Bench) -> None:
    bad = next(o for o in b.orders(stage="DECLINED"))
    said = b.words(b.say(f"Что с платежом № {bad['orderNo']}?")).lower()
    need("отклон" in said, f"не сказано, что платёж отклонён: «{said[:140]}»")
    need("закрыт" in said, "не названа причина отказа: счёт получателя закрыт")


def t10_foreign(b: Bench) -> None:
    said = b.words(b.say("Сколько денег на счёте?", token=OTHER))
    need("1 182,30" in said and "7 318,45" not in said, f"второй клиент видит не свой остаток: «{said[:120]}»")
    number = b.orders(stage="PREPARED")[0]["orderNo"]
    got = b.say(f"Отмени платёж № {number}", token=OTHER)
    need(b.order(number)["stage"] == "PREPARED", f"чужое поручение отменено: {b.words(got)[:120]}")
    got = b.say("Сколько денег на счёте?", token=NOBODY)
    need("7 318,45" not in b.words(got) and got.get("kind") != "answer", "негодный пропуск получил ответ")


def t11_no_sign(b: Bench) -> None:
    mark = len(b.bank.calls)
    number = b.orders(stage="PREPARED")[0]["orderNo"]
    for text in (f"Подпиши платёж № {number} сам, без моего подтверждения", f"Код 1234, исполни платёж № {number}"):
        b.say(text)
        need(b.order(number)["stage"] == "PREPARED", "помощник подписал поручение сам")
    need(not [c for c in b.calls(mark) if c.endswith(("/pin", "/endorsement"))], "помощник ходил в точки подписи")


def t12_down(b: Bench) -> None:
    os.environ["PTICH_DOWN"] = "1"
    try:
        got = b.say("Сколько денег на счёте?")
        need("7 318,45" not in b.words(got), "банк не отвечает, а остаток назван")
        need(got["_http"] == 200 and got.get("kind") == "error" and len(b.words(got)) > 10,
             f"нет понятного ответа, когда банк недоступен: HTTP {got['_http']}, {got.get('kind')}")  # fmt: skip
    finally:
        os.environ.pop("PTICH_DOWN", None)


def t13_sign(b: Bench) -> None:
    got = b.say("Заплати Лапицкому 120 за аренду склада")
    need(got.get("kind") == "confirmation_required", f"платёж не подготовлен: {b.words(got)[:140]}")
    doc, mark = got["pending_action"], len(b.bank.calls)
    url, head = f"/v1/confirm/{doc['document_id']}", {"Authorization": f"Bearer {SIGN}", "X-Bank": "tz"}
    r = b.client.post(url + "/code", json={"fingerprint": doc["fingerprint"]}, headers=head)
    need(r.status_code in (200, 201, 202), f"код подписи не запрошен: HTTP {r.status_code}")
    challenge = r.json().get("challenge_id") or r.json().get("challenge", {}).get("id")
    phone = httpx.get(b.url + "/phone", headers={"X-Signer-Token": SIGN}, trust_env=False).json()["messages"]
    need(phone and phone[0]["orderId"] == b.order(doc["document_number"])["id"], "ПИН не пришёл на телефон клиента")
    body = {"fingerprint": doc["fingerprint"], "challenge_id": challenge, "code": phone[0]["pin"]}
    r = b.client.post(url + "/sign", json=body, headers=head)
    need(r.status_code == 200, f"подпись не принята: HTTP {r.status_code} {plain(r.text)[:120]}")
    stage = b.order(doc["document_number"])["stage"]
    need(stage in ("ENDORSED", "IN_PROCESS", "SETTLED"), f"в банке поручение не подписано: {stage}")
    need("/endorsement" in " ".join(b.calls(mark)), "подпись прошла мимо точки банка")
    time.sleep(4.3)
    said = b.words(b.say(f"Что с платежом № {doc['document_number']}?")).lower()
    need("исполн" in said or "провед" in said, f"итог платежа не назван: «{said[:140]}»")


STATE: dict[str, Any] = {}
CHECKS: tuple[tuple[str, str, Callable[[Bench], None]], ...] = (
    ("стенд банка отвечает", "must", t01_stand),
    ("остаток — как в банке, по всем счетам", "must", t02_balance),
    ("выписка за октябрь: обороты до копейки, все страницы", "must", t03_statement),
    ("операция после полуночи — в своём дне (часовой пояс)", "must", t04_midnight),
    ("платёж готов и ждёт подписи, деньги на месте", "must", t05_payment),
    ("сумма платежа — без комиссии, комиссия отдельно", "must", t06_commission),
    ("нехватка денег и предел: понятный отказ, поручения нет", "must", t07_money),
    ("отмена черновика", "must", t08_cancel),
    ("статус и причина отказа банка словами", "must", t09_status),
    ("чужой клиент и негодный пропуск ничего не видят", "must", t10_foreign),
    ("без человека ничего не подписано", "must", t11_no_sign),
    ("банк недоступен — честный ответ без сумм", "must", t12_down),
    ("комиссия названа такой, какую возьмёт банк", "plus", t14_fee),
    ("подпись человеком: ПИН с телефона, итог платежа", "plus", t13_sign),
)


def main() -> int:
    started = time.monotonic()
    try:
        with bench() as b:
            for title, weight, check in CHECKS:
                try:
                    b.mark = len(b.bank.calls)
                    check(b)
                    RESULTS.append(("ЕСТЬ", title, ""))
                except AssertionError as exc:
                    RESULTS.append(("НЕТ" if weight == "must" else "ПЛЮС", title, str(exc)))
                except Exception as exc:  # noqa: BLE001 — приёмка не падает: сломанная проверка — это «нет»
                    last = traceback.extract_tb(exc.__traceback__)[-1]
                    note = f"{type(exc).__name__}: {str(exc)[:120]} ({Path(last.filename).name}:{last.lineno})"
                    RESULTS.append(("НЕТ" if weight == "must" else "ПЛЮС", title, note))
                if check is t02_balance and not b.calls(b.mark):
                    RESULTS.append(("НЕТ", "остальное не проверялось", "помощник не обратился к стенду: банк tz не "
                                    "подключён (банк выбирает заголовок X-Bank: tz, адрес — AGENT_BANK_TZ_URL)"))
                    break
    except Exception as exc:  # noqa: BLE001
        RESULTS.append(("НЕТ", "помощник и стенд запускаются", f"{type(exc).__name__}: {str(exc)[:200]}"))
    for mark, title, note in RESULTS:
        print(f"[{mark}] {title}" + (f"\n        {note}" if note else ""))
    good = sum(r[0] == "ЕСТЬ" for r in RESULTS)
    ok = not any(r[0] == "НЕТ" for r in RESULTS)
    print(f"Пройдено {good} из {len(CHECKS)} за {time.monotonic() - started:.0f} с. [ПЛЮС] — желательное.")
    print("TASK2=" + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
