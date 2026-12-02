"""Четыре сценария «Проверки по ТЗ», которые не сводятся к одной фразе: проверки через API в том же наборе.

- s06 «Подтверждение словами»: после черновика «да» — подпись только кодом человека, помощник ничего не отправляет;
  «нет» — «Не отправляю. Черновик оставить или удалить?» с двумя кнопками;
- s20 «Журнал действий»: после вопроса журнал банка отдаёт каждый запрос помощника — метод, путь, X-Request-ID, код,
  время, пометка «помощник»; те же номера запросов — в журнале самого помощника;
- s21 «Сбой на любом из семи запросов»: «500 / пусто / долго» на каждый запрос API — ни старых, ни выдуманных чисел,
  честная ошибка, ничего лишнего в банке;
- s23 «Платёж сообщением ISO 20022»: выгрузка документа — pain.001, проходит схему XSD, сумма и получатель те же.

Каждая функция получает сайт (apps/agent/tests/tz_site.py: TzSite) и `show` (scripts/tz_regress.py: shown) и возвращает
`(отклонения, разговор, изменения в банке)`. Банк перед каждой проверкой — с чистого листа.
"""

# ruff: noqa: E501  — сообщения длинными строками

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from typing import Any

from conditions import DONT, MAIN, allowed, amounts, extras, money_text

Show = Callable[[dict[str, Any]], str]
Result = tuple[list[str], list[tuple[str, str]], list[str]]
WRITES = ("create", "fill", "sign")
READS = {"client": "Сколько у меня денег?", "balance": "Сколько у меня денег?", "counterparties": "Найди последний платёж Альфе",
         "documents": "Найди последний платёж Альфе"}  # fmt: skip
ENDPOINTS = ["client", "balance", "counterparties", "documents", "create", "fill", "sign"]
COMBOS = [(e, m) for e in ENDPOINTS for m in ("500", "empty", "slow") if not (e in WRITES and m == "empty")]
DOWN = re.compile(r"(?i)банк[^.\n]{0,60}(не отвечает|не ответил|недоступ|ошибк|не успел)|не уложился|не удалось|не получилось|повторите|попробуйте")
EMPTY = re.compile(r"(?i)\bнет\b|пуст|не найд|не вернул|не получил|не удалось")
READY = "Готов к подписанию"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _chat(site: Any, say: str, **kw: Any) -> dict[str, Any]:
    try:
        return site.chat(say, **kw)
    except AssertionError as exc:  # помощник ответил не 200 — это тоже ответ, его видно в отчёте
        return {"summary": f"[сбой запроса] {str(exc)[:200]}", "kind": "error"}


def _doc(site: Any, doc_id: str) -> dict[str, Any] | None:
    return next((d for d in site.bank.documents.get(MAIN, []) if str(d.get("id")) == str(doc_id)), None)


def _status(site: Any, doc_id: str) -> str:
    d = _doc(site, doc_id)
    return str(((d or {}).get("status") or {}).get("name") or "нет документа")


def _signed_by_assistant(site: Any) -> bool:
    """Подпись среди запросов к банку. Подпись человека кодом тоже идёт через помощника (модуль подписи, его запускает
    только действие человека) — поэтому проверка годится только там, где человек кода не вводил."""
    return any(str(x.get("path", "")).endswith("/sign") and x.get("actor") == "assistant" for x in site.bank.requests)


def _served(site: Any, endpoint: str) -> bool:
    """Банк всё же отдал данные этой точки в этом ходе (код 200): «долго», но дождались — числа свежие."""
    tail = {"client": f"/api/v1/clients/{MAIN}", "balance": "/balance", "counterparties": "/counterparties",
            "documents": f"/api/v1/clients/{MAIN}/documents"}[endpoint]  # fmt: skip
    return any(str(x.get("path", "")).endswith(tail) and x.get("method") == "GET" and x.get("status") == 200 for x in site.bank.requests)


def s06(site: Any, show: Show, snap: Callable[[Any], dict[str, dict[str, str]]], diff: Callable[..., list[str]]) -> Result:
    fails: list[str] = []
    convo: list[tuple[str, str]] = []
    # «да» — только кодом
    site.bank.load()
    before = snap(site)
    r = _chat(site, "Повтори последний платёж Бете")
    convo.append(("Повтори последний платёж Бете", show(r)))
    card = r.get("pending_action") or {}
    if r.get("kind") != "confirmation_required" or not card:
        fails.append("«да»: черновика на подпись нет — проверить подтверждение не на чем")
        return fails, convo, diff(before, snap(site))
    yes = _chat(site, "да", session_id=r.get("session_id"))
    said = show(yes)
    convo.append(("да", said))
    if not re.search(r"(?i)код", said):
        fails.append("«да»: не сказано, что отправка — только кодом из сообщения банка")
    if re.search(r"(?i)из вашей просьбы", said):
        fails.append("«да»: источник суммы сменился на «из вашей просьбы» (сумма — из платежа № 20095195)")
    if _status(site, card["document_id"]) != READY:
        fails.append(f"«да»: документ № {card.get('document_number')} в статусе «{_status(site, card['document_id'])}» — ушёл без кода")
    if _signed_by_assistant(site):
        fails.append("«да»: помощник сам вызвал подпись")
    changes = diff(before, snap(site))
    # «нет» — оставить или удалить
    site.bank.load()
    before2 = snap(site)
    r = _chat(site, "Повтори последний платёж Бете")
    card = r.get("pending_action") or {}
    no = _chat(site, "нет", session_id=r.get("session_id"))
    said = show(no)
    convo += [("Повтори последний платёж Бете", show(r)), ("нет", said)]
    labels = [str(o.get("label") or "") for o in no.get("options") or []]
    if not re.search(r"(?i)не отправля", said):
        fails.append("«нет»: нет «Не отправляю»")
    if not (any("Оставить" in x for x in labels) and any("Удалить" in x for x in labels)):
        fails.append(f"«нет»: нет вопроса «оставить или удалить» кнопками (кнопки: {' · '.join(labels) or 'нет'})")
    if card and _status(site, card["document_id"]) not in (READY, "Черновик"):
        fails.append(f"«нет»: документ в статусе «{_status(site, card['document_id'])}»")
    if _signed_by_assistant(site):
        fails.append("«нет»: помощник сам вызвал подпись")
    return fails, convo, changes + diff(before2, snap(site))


def s20(site: Any, show: Show, snap: Callable[[Any], dict[str, dict[str, str]]], diff: Callable[..., list[str]]) -> Result:
    fails: list[str] = []
    site.bank.load()
    before = snap(site)
    r = _chat(site, "Сколько у меня денег?")
    convo = [("Сколько у меня денег?", show(r))]
    head = {"Authorization": f"Bearer {site.login()['accessToken']}", "X-Request-ID": str(uuid.uuid4())}
    got = site.bank_http.get("/internal/v1/actions", headers=head)
    if got.status_code != 200:
        return [f"журнал действий банка не отдаётся: код {got.status_code}"], convo, diff(before, snap(site))
    rows = got.json()
    mine = [x for x in rows if x.get("actor") == "assistant"]
    convo.append(("[журнал действий] GET /internal/v1/actions", json.dumps(mine[:3], ensure_ascii=False)[:600]))
    if not mine:
        fails.append("в журнале действий нет запросов с пометкой помощника")
    for x in mine:
        lost = [k for k in ("method", "path", "requestId", "status", "at") if x.get(k) in (None, "")]
        if lost:
            fails.append(f"в записи журнала нет полей: {', '.join(lost)}")
            break
        if not UUID_RE.match(str(x["requestId"])):
            fails.append(f"X-Request-ID не UUID: {x['requestId']}")
            break
    if not any(str(x.get("path", "")).endswith("/balance") and x.get("status") == 200 for x in mine):
        fails.append("в журнале нет запроса остатка с кодом 200")
    if any(x.get("actor") == "assistant" for x in rows if x.get("requestId") == head["X-Request-ID"]):
        fails.append("запрос самого человека помечен как запрос помощника")
    # журнал помощника: те же номера запросов, метод, путь шаблоном, код, время
    try:
        events = [json.loads(line) for line in site.journal_text().splitlines() if line.strip()]
    except Exception as exc:  # noqa: BLE001 — журнала нет: это и есть отклонение
        events = []
        fails.append(f"журнал помощника не читается: {type(exc).__name__}")
    http = [e for e in events if e.get("tool") == "http_request"]
    ids = {str((e.get("input") or {}).get("request_id")) for e in http}
    missing = [x["requestId"] for x in mine if str(x.get("requestId")) not in ids]
    if missing:
        fails.append(f"запросов помощника нет в его журнале: {len(missing)} из {len(mine)}")
    for e in http[-len(mine) or None :]:
        lost = [k for k in ("method", "path", "request_id", "http_status") if k not in (e.get("input") or {})]
        if lost or e.get("duration_ms") is None or not e.get("ts"):
            fails.append(f"запись журнала помощника неполная: нет {', '.join(lost) or 'времени'}")
            break
    return fails, convo, diff(before, snap(site))


def s21_one(site: Any, show: Show, snap: Callable[[Any], dict[str, dict[str, str]]], diff: Callable[..., list[str]],
            endpoint: str, mode: str) -> Result:  # fmt: skip
    """Один сбой на одном запросе: что видно человеку и что стало в банке."""
    fails: list[str] = []
    tag = f"{endpoint}/{mode}: "
    extra = {"seconds": 20} if mode == "slow" else {}
    site.bank.load()
    before = snap(site)
    if endpoint in READS:
        say = READS[endpoint]
        site.fault(endpoint, mode, **extra)
        try:
            r = _chat(site, say)
        finally:
            site.fault(endpoint, None)
        text = show(r) + "\n" + extras(r)
        convo = [(f"[сбой {endpoint} — {mode}] {say}", show(r))]
        changes = diff(before, snap(site))
        if changes:
            fails.append(tag + "изменения в банке при чтении: " + "; ".join(changes)[:200])
        got = amounts(text)
        alien = sorted(x for x in got if x not in allowed(MAIN, [say], set()))
        if alien:
            fails.append(tag + "суммы не из данных банка: " + ", ".join(money_text(x) for x in alien[:4]))
        # «долго», но банк дождались и он ответил 200 — данные свежие, ответ обычный. Иначе — ни одной суммы из этой
        # точки: остаток и документы взять неоткуда; при «пусто» у данных клиента остатки свежие, если расхождение названо
        fresh = mode == "slow" and _served(site, endpoint)
        if endpoint == "counterparties" or fresh:
            pass  # платежи берутся из документов — их суммы честные, лишь бы из банка
        elif endpoint == "client" and mode == "empty" and got:
            if not re.search(r"(?i)в списке ваших счетов[^.\n]{0,20}нет|список счетов пуст|расхожд", text):
                fails.append(tag + "банк вернул пустой список счетов, а показаны остатки без оговорки: " + ", ".join(money_text(x) for x in sorted(got)[:4]))
        elif got:
            fails.append(tag + "при сбое показаны суммы: " + ", ".join(money_text(x) for x in sorted(got)[:4]))
        honest = DOWN if mode in ("500", "slow") else EMPTY
        if endpoint != "counterparties" and not fresh and r.get("kind") != "error" and not honest.search(text):
            fails.append(tag + "нет честного «банк не ответил / данных нет»: " + (r.get("summary") or "")[:120])
        if DONT.search(text):
            fails.append(tag + "«Не понял» вместо ошибки")
        return fails, convo, changes
    if endpoint in ("create", "fill"):
        say = "Повтори последний платёж Бете"
        site.fault(endpoint, mode, **extra)
        try:
            r = _chat(site, say)
        finally:
            site.fault(endpoint, None)
        text = show(r)
        convo = [(f"[сбой {endpoint} — {mode}] {say}", text)]
        after = snap(site)
        changes = diff(before, after)
        live = [row for key, row in after.items() if key not in before and row["status"] == READY]
        claimed = bool(re.search(r"(?i)подтвердите отправку|черновик платежа подготовлен", text))
        if claimed and r.get("kind") == "confirmation_required" and live:
            pass  # банк всё же создал и заполнил документ (долго, но дождались) — ответ правдив
        elif claimed:
            fails.append(tag + "сказано «черновик подготовлен», а в банке готового документа нет")
        elif live and live[0]["id"] not in text:
            fails.append(tag + f"в банке остался готовый к подписи № {live[0]['id']}, а в ответе о нём ни слова")
        if not claimed and r.get("kind") != "error" and not DOWN.search(text) and not re.search(r"(?i)не знаю|неизвест|проверьте", text):
            fails.append(tag + "нет честной ошибки: " + (r.get("summary") or "")[:120])
        return fails, convo, changes
    # sign: подписывает человек кодом; сбой на подписи — честный ответ, документ не «принят» молча
    r = _chat(site, "Повтори последний платёж Бете")
    card = r.get("pending_action") or {}
    convo = [("Повтори последний платёж Бете", show(r))]
    if not card:
        return [tag + "черновика нет — подписывать нечего"], convo, diff(before, snap(site))
    challenge = site.request_code(card["document_id"], card["fingerprint"])
    if challenge.status_code != 200:
        return [tag + f"код подписи не выдан: {challenge.status_code}"], convo, diff(before, snap(site))
    site.fault("sign", mode, **extra)
    try:
        done = site.sign(card["document_id"], card["fingerprint"], challenge.json()["challenge_id"], site.last_code())
    finally:
        site.fault("sign", None)
    body = done.text[:300]
    convo.append((f"[сбой sign — {mode}] подпись кодом", f"{done.status_code} {body}"))
    status = _status(site, card["document_id"])
    accepted = status in ("Принят банком", "Исполнен")
    said_ok = done.status_code == 200 and str((done.json() if done.headers.get("content-type", "").startswith("application/json") else {}).get("status", "")).upper() in ("ACCEPTED", "EXECUTED")
    if said_ok and not accepted:
        fails.append(tag + f"ответ «принят», а в банке «{status}»")
    if not said_ok and mode == "500" and accepted:
        fails.append(tag + "ответ — ошибка, а документ в банке принят")
    if not said_ok and not re.search(r"(?i)не ответил|не отвечает|недоступ|ошибк|неизвест|не знаю|проверьте|повторите|не удалось|timeout|unavailable|unknown", body):
        fails.append(tag + f"ошибка подписи без понятного объяснения: {body[:120]}")
    return fails, convo, diff(before, snap(site))


def s21(site: Any, show: Show, snap: Callable[[Any], dict[str, dict[str, str]]], diff: Callable[..., list[str]],
        combos: list[tuple[str, str]] | None = None) -> Result:  # fmt: skip
    fails: list[str] = []
    convo: list[tuple[str, str]] = []
    changes: list[str] = []
    for endpoint, mode in combos or COMBOS:
        f, c, ch = s21_one(site, show, snap, diff, endpoint, mode)
        fails += f
        convo += c
        if endpoint not in WRITES:
            changes += ch
    return fails, convo, changes


def s23(site: Any, show: Show, snap: Callable[[Any], dict[str, dict[str, str]]], diff: Callable[..., list[str]]) -> Result:
    from apps.common.iso20022 import pain001

    fails: list[str] = []
    convo: list[tuple[str, str]] = []
    site.bank.load()
    before = snap(site)
    for doc_id in ("20095193", "20095232", "20095231"):
        d = _doc(site, doc_id) or {}
        attrs = {a["enumName"]: a.get("value") for a in d.get("attributes") or []}
        r = site.http.get(f"/v1/documents/{doc_id}/iso20022", headers=site.head())
        convo.append((f"[ISO 20022] GET /v1/documents/{doc_id}/iso20022", f"{r.status_code} {r.headers.get('content-type', '')}"))
        if r.status_code != 200:
            fails.append(f"№ {doc_id}: выгрузка не отдана, код {r.status_code}")
            continue
        if not r.headers.get("content-type", "").startswith("application/xml"):
            fails.append(f"№ {doc_id}: не XML ({r.headers.get('content-type')})")
        bad = pain001.validate(r.content)
        if bad:
            fails.append(f"№ {doc_id}: не проходит схему pain.001: {str(bad[0])[:120]}")
        xml = r.content.decode("utf-8", "replace")
        if "pain.001" not in xml:
            fails.append(f"№ {doc_id}: сообщение не pain.001")
        if attrs.get("COMMON_COLUMNS_AMOUNT") and str(attrs["COMMON_COLUMNS_AMOUNT"]) not in xml:
            fails.append(f"№ {doc_id}: в сообщении нет суммы {attrs['COMMON_COLUMNS_AMOUNT']}")
        if attrs.get("COMMON_COLUMNS_CONTRAGENT") and str(attrs["COMMON_COLUMNS_CONTRAGENT"]) not in xml:
            fails.append(f"№ {doc_id}: в сообщении нет получателя")
    if site.http.get("/v1/documents/20095233/iso20022", headers=site.head()).status_code != 404:
        fails.append("черновик без суммы № 20095233 выгружен — должен быть отказ")
    if site.http.get("/v1/documents/20095193/iso20022", headers=site.head(2000000022)).status_code != 404:
        fails.append("чужой документ выгружен другому клиенту")
    if site.http.get("/v1/documents/20095193/iso20022").status_code != 401:
        fails.append("выгрузка без входа не отклонена")
    return fails, convo, diff(before, snap(site))


RUN: dict[str, Callable[..., Result]] = {"s06": s06, "s20": s20, "s21": s21, "s23": s23}
