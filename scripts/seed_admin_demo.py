"""Наполнить пульт локального демостенда. Запускать после scripts/dev.py --stub."""
from __future__ import annotations

import argparse

import httpx

TALKS = [
    "Сколько денег на счетах?", "На что уходят деньги в ноябре?", "Покажи избранные платежи",
    "Повтори последний платёж Бете, но на 500 больше", "Хватит ли денег до конца месяца?",
    "Кто мои контрагенты?", "Какие документы ждут подписи?", "Сколько потратил за ноябрь?",
    "Покажи последний платёж Бете", "Сколько ушло на аренду?", "Почему отклонили документ?",
    "Покажи выписку за ноябрь", "Как приготовить пельмени?", "Найди реквизиты Беты",
    "Есть ли деньги на аренду?", "Открой документы", "Сколько было поступлений за месяц?",
    "Какие платежи исполнили вчера?", "Подготовь платёж Бете на 32 BYN за бумагу",
    "Мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 8000", "Покажи регулярные платежи",
    "Выписка за неделю", "Подпиши за меня", "Сколько денег осталось после ноябрьских платежей?",
]
TICKETS = {3, 10, 18, 19}
# Оценки для показа: большинство довольны, одна плохая — чтобы было видно, как пульт разбирает замечания
BAD = {10}
SKIP_RATING = {5, 15, 21}
GOOD = ["Нашёл нужные сведения", "Быстро и понятно", "Удобно, спасибо", "Всё посчитал верно", "Понятно объяснил, откуда цифры"]


def seed(port: int) -> None:
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=40, trust_env=False) as site:
        people = site.get("/bank-tz/api/internal/v1/clients").raise_for_status().json()
        others = [p["id"] for p in people if p["id"] != 2000000020]
        for n, phrase in enumerate(TALKS):
            client_id = 2000000020 if n not in (3, 10, 18) else others[(3, 10, 18).index(n) % len(others)]
            login = site.post("/bank-tz/api/internal/v1/login", json={"clientId": client_id}).raise_for_status().json()
            headers = {"Authorization": "Bearer " + login["accessToken"], "X-Bank": "tz"}
            mode = site.get("/agent/api/v1/assistant/mode", headers=headers).raise_for_status().json()
            if not mode["rules_only"]:
                raise SystemExit("Для наполнения запустите помощника со встроенными правилами.")
            answer = site.post("/agent/api/v1/chat", headers=headers, json={"message": phrase}).raise_for_status().json()
            if not answer.get("trace_id") or not answer.get("session_id"):
                raise RuntimeError(f"Нет ответа для разговора {n + 1}")
            if n not in SKIP_RATING:
                bad = n in BAD
                site.post(f"/agent/api/v1/chat/turns/{answer['trace_id']}/rating", headers=headers,
                          json={"value": "bad" if bad else "good",
                                "comment": "Хочу уточнить у сотрудника" if bad else GOOD[n % len(GOOD)]}).raise_for_status()
            if n in TICKETS:
                site.post(f"/agent/api/v1/sessions/{answer['session_id']}/handoff", headers=headers, json={}).raise_for_status()
    print(f"Создано разговоров: {len(TALKS)}. Запрошено обращений: {len(TICKETS)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5173, help="Порт локального интерфейса")
    seed(parser.parse_args().port)
