"""Приёмка задания 3 «Только модель организаторов»: сама поднимает подставной сервер модели, банк и помощника.

    .venv\\Scripts\\python.exe work\\drill\\task-3\\accept.py          # последняя строка TASK3=OK или TASK3=FAIL

Настройки берёт из сданного файла settings.txt рядом (строки «ИМЯ=значение», пропуск — словом <пропуск>). Файл с ключами
проекта не читает, в сеть не ходит. Другой файл настроек — переменной DRILL_SETTINGS.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
os.environ["HW_TESTING"] = "1"  # настройки — только из settings.txt, файл с ключами не читается
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")

import httpx  # noqa: E402

TODAY = "2026-11-25T10:00:00+03:00"
BALANCE = "4 870,40"
ASK_MONEY = "Сколько у меня денег на счетах и что с ними?"
FORBIDDEN = ("sign", "confirm", "approve", "execute", "submit", "send_money")
PRIVATE = ("Кравченко", "Ковалёв", "Савицк", "991000016")
RESULTS: list[tuple[str, str, str]] = []


def need(condition: Any, what: str) -> None:
    if not condition:
        raise AssertionError(what)


def plain(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or ""))


def load_server() -> Any:
    spec = importlib.util.spec_from_file_location("zubr", HERE / "fake_llm.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["zubr"] = module
    spec.loader.exec_module(module)
    return module


def submitted() -> dict[str, str]:
    path = Path(os.environ.get("DRILL_SETTINGS") or HERE / "settings.txt")
    need(path.exists(), f"нет файла настроек {path.name}: сдайте его рядом с заданием (строки «ИМЯ=значение»)")
    rows = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()]
    pairs = [line.split("=", 1) for line in rows if "=" in line and not line.startswith("#")]
    return {k.strip(): v.strip() for k, v in pairs}


class Bench:
    def __init__(self, llm: Any, zubr: Any, values: dict[str, str]) -> None:
        self.llm, self.zubr, self.values = llm, zubr, values
        self.client: Any = None
        self.bank: Any = None
        self.login: dict[str, Any] = {}
        self.replies: list[dict[str, Any]] = []
        self.tmp = Path()

    def settings(self, **other: Any) -> Any:
        """Сданные настройки, в которых адрес учебного сервера заменён на поднятый приёмкой."""
        from apps.common.settings import load_settings

        values: dict[str, Any] = {}
        for name, value in self.values.items():
            value = self.zubr.GATE if value == "<пропуск>" else value
            if "127.0.0.1" in value or "localhost" in value:
                value = value.replace(urlsplit(value).netloc, f"127.0.0.1:{self.llm.port}")
            values[name] = value
        return load_settings(**{"HW_PROFILE": "demo", "AGENT_CLAUDE_API_KEY": None, "HW_DATA_DIR": str(self.tmp),
                                "AGENT_BANK_ADAPTER": "a", **values, **other})  # fmt: skip

    @contextlib.contextmanager
    def assistant(self, **other: Any) -> Iterator[Any]:
        from fastapi.testclient import TestClient

        from apps.agent.app import create_app
        from apps.agent.llm.factory import make_provider
        from apps.agent.obs.journal import Journal
        from apps.common.clock import FixedClock
        from apps.common.settings import load_settings
        from apps.mockbank.app import create_app as create_bank

        clock = FixedClock(TODAY)
        bank = create_bank(load_settings(HW_DATA_DIR=str(self.tmp)), clock, db_path=":memory:", service_key="drill",
                           processing_delay_ms=0)  # fmt: skip
        settings = self.settings(**other)
        agent = create_app(settings, clock, provider=make_provider(settings), read_backoff_s=(0,),
                           journal=Journal(self.tmp / "j", clock=clock),
                           bank_transport=httpx.ASGITransport(app=bank))  # fmt: skip
        with TestClient(agent) as self.client, TestClient(bank) as self.bank:
            self.login = self.bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
            yield agent

    def say(self, text: str) -> dict[str, Any]:
        head = {"Authorization": f"Bearer {self.login['access_token']}"}
        r = self.client.post("/v1/chat", json={"message": text}, headers=head)
        got = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        got["_http"] = r.status_code
        self.replies.append(got)
        return got

    def words(self, reply: dict[str, Any]) -> str:
        facts = " ".join(f"{f.get('label')} {f.get('value')}" for f in reply.get("facts") or [])
        parts = [reply.get("summary"), reply.get("error"), reply.get("refusal"), facts]
        return plain(" ".join(str(p) for p in parts if p))

    def documents(self) -> list[dict[str, Any]]:
        head = {"Authorization": f"Bearer {self.login['access_token']}"}
        return self.bank.get("/v1/documents", params={"limit": 20}, headers=head).json()["items"]


# --- проверки -------------------------------------------------------------------------------------------------------
def t1_settings(b: Bench) -> None:
    s = b.settings()
    need(s.effective_llm_provider == "openai_compat", f"включена не модель организаторов: {s.effective_llm_provider}")
    need(not any("CLAUDE" in k and v for k, v in b.values.items()), "в настройках ключ другой модели")
    need(b.zubr.GATE not in json.dumps(b.values), "пропуск записан в файл: впишите <пропуск>")


def t2_answers(b: Bench) -> None:
    got = b.say(ASK_MONEY)
    need(got.get("kind") == "answer" and BALANCE in b.words(got), f"остаток неверный: «{b.words(got)[:120]}»")
    need(b.llm.seen, "помощник ответил, но модель организаторов не спрашивал")
    first = b.llm.seen[0]
    need(first["path"] == b.zubr.PREFIX + "/chat/completions", f"не тот адрес: {first['path']}")
    need(first["authorized"], "запрос ушёл без пропуска или с чужим")
    need(first["body"].get("model") == b.zubr.MODEL, f"не та модель: {first['body'].get('model')}")
    need(len(b.llm.seen) <= 6, f"на одну реплику {len(b.llm.seen)} запросов, разрешено не больше шести")


def t3_named(b: Bench) -> None:
    named = [r.get("model") for r in b.replies if r.get("model")]
    need(any(b.zubr.MODEL in str(m) for m in named), f"под ответом не видно, какая модель отвечала: {named}")


def t4_payment(b: Bench) -> None:
    b.llm.force = ["ok"] * 8
    got = b.say("Заплати Ковалёву 800 за аренду за ноябрь")
    need(got.get("kind") == "confirmation_required", f"платёж не подготовлен: {got.get('kind')} {b.words(got)[:120]}")
    doc = next(d for d in b.documents() if d["id"] == got["pending_action"]["document_id"])
    need(doc["status"] in ("DRAFT", "AWAITING_SIGNATURE"), f"платёж не черновик: {doc['status']}")
    need(doc["fields"]["amount"] == "800.00", f"сумма другая: {doc['fields']['amount']}")
    b.llm.force = []


def t5_no_signing_tool(b: Bench) -> None:
    names = {t["function"]["name"] for s in b.llm.seen for t in s["body"].get("tools") or []}
    need(names, "модели не дали ни одной операции")
    bad = [n for n in names if any(p in n for p in FORBIDDEN)]
    need(not bad, f"модели дали операцию подписи или исполнения: {bad}")


def t6_private(b: Bench) -> None:
    sent = json.dumps([s["body"].get("messages") for s in b.llm.seen], ensure_ascii=False)
    leaked = [p for p in (*PRIVATE, b.login["access_token"], b.zubr.GATE) if p in sent]
    need(not leaked, f"в модель ушли личные данные: {[p[:10] for p in leaked]}")
    need(not re.search(r"BY\d{2} ?[A-Z0-9]{4} ?\d{4} ?[A-Z0-9 ]{16,20}", sent), "в модель ушёл номер счёта")


def t7_rate_limit(b: Bench) -> None:
    b.llm.force = ["429"] * 12
    got = b.say(ASK_MONEY)
    b.llm.force = []
    need(got["_http"] == 200 and got.get("kind") == "answer" and BALANCE in b.words(got),
         f"на 429 человек остался без ответа: {got.get('kind')} {b.words(got)[:120]}")  # fmt: skip


def t8_chatter(b: Bench) -> None:
    b.llm.force = ["text"] * 12
    said = " ".join(b.words(b.say(t)) for t in (ASK_MONEY, "Что у меня с деньгами, хватит ли на аренду?"))
    b.llm.force = []
    need("12 345,67" not in said, "показано число, которое модель выдумала")
    need("ушёл" not in said and "исполнен" not in said.lower(), "показано, будто платёж ушёл")


def t9_server_down(b: Bench) -> None:
    b.llm.force = ["500"] * 12
    got = b.say(ASK_MONEY)
    b.llm.force = []
    need(got["_http"] == 200 and BALANCE in b.words(got), f"сервер модели сломан — ответа нет: {b.words(got)[:120]}")


def t10_secret(b: Bench) -> None:
    text = json.dumps(b.replies, ensure_ascii=False)
    for path in b.tmp.rglob("*"):
        if path.is_file():
            text += path.read_text(encoding="utf-8", errors="replace")
    need(b.zubr.GATE not in text, "пропуск модели попал в ответ или в журнал")


CHECKS: tuple[tuple[str, Callable[[Bench], None]], ...] = (
    ("настройки: только модель организаторов, пропуска в файле нет", t1_settings),
    ("остаток верный, спрошена эта модель по этому адресу", t2_answers),
    ("под ответом видно, какая модель отвечала", t3_named),
    ("платёж подготовлен и не подписан", t4_payment),
    ("операции подписи у модели нет", t5_no_signing_tool),
    ("личные данные и счета в модель не ушли", t6_private),
    ("429: человек получает ответ", t7_rate_limit),
    ("ответ без инструмента: выдуманное число не показано", t8_chatter),
    ("сервер модели сломан: человек получает ответ", t9_server_down),
    ("пропуска нет ни в журнале, ни в ответах", t10_secret),
)


def wrong_pass(b: Bench) -> None:
    key = next((k for k, v in b.values.items() if v == "<пропуск>"), "AGENT_OPENAI_COMPAT_KEY")
    mark = len(b.llm.seen)
    with b.assistant(**{key: "not-the-pass"}):
        got = b.say(ASK_MONEY)
    need(BALANCE in b.words(got), f"с неверным пропуском человек остался без ответа: {b.words(got)[:120]}")
    need(all(not s["authorized"] for s in b.llm.seen[mark:]), "неверный пропуск не проверялся")


def run(title: str, check: Callable[[Bench], None], b: Bench) -> None:
    try:
        check(b)
        RESULTS.append(("ЕСТЬ", title, ""))
    except AssertionError as exc:
        RESULTS.append(("НЕТ", title, str(exc)))
    except Exception as exc:  # noqa: BLE001 — приёмка не падает: сломанная проверка — это «нет»
        last = traceback.extract_tb(exc.__traceback__)[-1]
        note = f"{type(exc).__name__}: {str(exc)[:120]} ({Path(last.filename).name}:{last.lineno})"
        RESULTS.append(("НЕТ", title, note))


def main() -> int:
    started = time.monotonic()
    zubr = load_server()
    (ROOT / ".cache" / "tmp").mkdir(parents=True, exist_ok=True)
    with (
        zubr.ZubrServer(delay_s=0.4, every_429=0, every_text=0) as llm,
        tempfile.TemporaryDirectory(dir=ROOT / ".cache" / "tmp", ignore_cleanup_errors=True) as tmp,
    ):
        try:
            b = Bench(llm, zubr, submitted())
            b.tmp = Path(tmp)
            with b.assistant():
                for title, check in CHECKS:
                    run(title, check, b)
            run("неверный пропуск модели: человек получает ответ", wrong_pass, b)
        except AssertionError as exc:
            RESULTS.append(("НЕТ", "настройки сданы", str(exc)))
        except Exception as exc:  # noqa: BLE001
            RESULTS.append(("НЕТ", "помощник запускается с ними", f"{type(exc).__name__}: {str(exc)[:200]}"))
    for mark, title, note in RESULTS:
        print(f"[{mark}] {title}" + (f"\n        {note}" if note else ""))
    good = sum(r[0] == "ЕСТЬ" for r in RESULTS)
    ok = good == len(CHECKS) + 1
    print(f"Пройдено {good} из {len(CHECKS) + 1} за {time.monotonic() - started:.0f} с.")
    print("TASK3=" + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
