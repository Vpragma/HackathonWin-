"""Испытание QR-входа. Поднимает собственный публичный стенд только на loopback и удаляет его данные."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BANK = "/bank-tz/api"
CID = 2000000020
QUESTIONS = ("Сколько денег на счетах?", "Покажи выписку за ноябрь", "Повтори последний платёж Бете")


def serve() -> None:
    import uvicorn
    from apps.site.__main__ import build_services, prepare_env, serve_in_thread, wait_ready
    from scripts.serve import create_app

    prepare_env(os.environ)
    services = build_services()
    for name, port, app in services:
        serve_in_thread(app, port, name)
    if not wait_ready([p for _, p, _ in services]):
        raise RuntimeError("Не все сервисы готовы")
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ["PORT"]), access_log=False, log_level="error")


def rss(pid: int) -> float:
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True)) / 1024


def quantiles(series: list[float]) -> dict:
    ordered = sorted(series)
    return {f"p{q}": round(ordered[math.ceil(q / 100 * len(ordered)) - 1], 3) for q in (50, 95)} if ordered else {}


async def measure(n: int, live: bool, base: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="qr-bank-") as directory:
        env = dict(os.environ, HW_PORT_BASE=str(base), PORT=str(base + 5), HW_PUBLIC="1", HW_PROFILE="public",
                   HW_DATA_DIR=directory, HW_WEB_DIST=str(ROOT / "apps/web/dist"), HW_DATA_KEY=secrets.token_hex(32),
                   HW_BANK_TZ="1", HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL="1" if live else "0",
                   HW_TZ_ROUTE="0" if live else "1", AGENT_LLM_PROVIDER="claude" if live else "stub",
                   AGENT_LLM_MODEL="claude-haiku-5-5", AGENT_LLM_BUDGET_USD="0.50" if live else "0",
                   AGENT_LLM_TOTAL_USD="0.50" if live else "0", HW_GUEST_BUDGET_USD="0.50",
                   HW_TELEGRAM_BOT="0", HW_NOTIFY="0", ANTHROPIC_BASE_URL="https://api.anthropic.com")
        env.pop("ANTHROPIC_API_KEY", None)
        with subprocess.Popen([sys.executable, __file__, "--server"], env=env, cwd=ROOT, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{base+5}", trust_env=False, timeout=100,
                                             transport=httpx.AsyncHTTPTransport(retries=2, limits=httpx.Limits(
                                                 max_connections=180, max_keepalive_connections=50, keepalive_expiry=1.0))) as site:
                    for _ in range(120):
                        if proc.poll() is not None:
                            raise RuntimeError("Локальный стенд завершился при запуске")
                        try:
                            if (await site.get("/_serve/config")).is_success:
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(.25)
                    else:
                        raise RuntimeError("Истекло время запуска стенда")
                    baseline = peak = rss(proc.pid)
                    done = asyncio.Event()
                    async def memory():
                        nonlocal peak
                        while not done.is_set():
                            peak = max(peak, rss(proc.pid))
                            await asyncio.sleep(.5)
                    first, turns, docs, sessions = [], [], set(), set()
                    visible: dict[str, set[str]] = {}
                    modes, failures = Counter(), Counter()
                    refused = 0

                    async def visitor(i: int):
                        nonlocal refused
                        try:
                            start = time.perf_counter()
                            (await site.get("/tz")).raise_for_status()
                            (await site.get(BANK + "/internal/v1/clients")).raise_for_status()
                            login = (await site.post(BANK + "/internal/v1/login", json={"clientId": CID, "visitor": str(uuid.uuid4())})).raise_for_status().json()
                            headers = {"Authorization": "Bearer " + login["accessToken"], "X-Bank": "tz"}
                            async def read(path):
                                h = {**headers, "X-Request-ID": str(uuid.uuid4())}
                                return (await site.get(BANK + "/api/v1/" + path, headers=h)).raise_for_status().json()
                            profile, _, _ = await asyncio.gather(read(f"clients/{CID}"), read(f"clients/{CID}/counterparties"),
                                                                 read(f"clients/{CID}/documents?limit=100"))
                            await asyncio.gather(*(read(f"accounts/{a}/balance") for a in profile["accounts"]))
                            first.append(time.perf_counter()-start)
                            sid = None
                            for q in QUESTIONS:
                                await asyncio.sleep(1.0 + (i % 7) * .17)
                                tick = time.perf_counter()
                                response = (await site.post("/agent/api/v1/chat", headers=headers,
                                                           json={"session_id": sid, "message": q})).raise_for_status().json()
                                turns.append(time.perf_counter()-tick)
                                if response["kind"] in {"error","refusal"}:
                                    refused += 1
                                    raise ValueError(response["kind"])
                                sid = response["session_id"]
                                modes[response.get("model") or "маршрут кода"] += 1
                            if not response.get("pending_action"):
                                raise ValueError("нет карточки")
                            doc = response["pending_action"]["document_id"]
                            own = await read(f"clients/{CID}/documents?limit=100")
                            if not any(str(row["id"]) == doc for row in own):
                                raise ValueError("нет своего документа")
                            if doc in docs or sid in sessions:
                                raise ValueError("совпали документы или разговор")
                            visible[doc] = {str(row["id"]) for row in own}
                            docs.add(doc)
                            sessions.add(sid)
                        except httpx.HTTPStatusError as err:
                            failures[f"HTTP {err.response.status_code} {err.request.url.path.split('/')[-1]}"] += 1
                        except (httpx.HTTPError, ValueError, KeyError) as err:
                            failures[str(err) if isinstance(err, ValueError) else type(err).__name__] += 1

                    monitor = asyncio.create_task(memory())
                    try:
                        await asyncio.gather(*(visitor(i) for i in range(n)))
                    finally:
                        done.set()
                        await monitor
                    for owner, seen in visible.items():
                        if (seen & docs) != {owner}:
                            failures["виден документ другого гостя"] += 1
                    spend = Path(directory) / "agent/llm_spend.json"
                    cost = json.loads(spend.read_text()) if spend.exists() else {}
                    return dict(guests=n, live=live, completed=len(docs), errors=failures, refusals=refused,
                                first_screen_data_s=quantiles(first), chat_s=quantiles(turns), responses=len(turns),
                                rss_start_mib=round(baseline),rss_peak_mib=round(peak),models=modes,
                                model_calls=cost.get("calls",0), spent_usd=cost.get("total_usd","0"))
            finally:
                proc.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guests", type=int, default=100)
    parser.add_argument("--port-base", type=int, default=8710)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--server", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.server:
        serve()
    elif 1 <= args.guests <= (20 if args.live else 150):
        print(json.dumps(asyncio.run(measure(args.guests, args.live, args.port_base)), ensure_ascii=False))
    else:
        parser.error("Допустимо 1–150 гостей на правилах или до 20 на модели")
