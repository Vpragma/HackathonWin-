"""Генератор 200 новых фраз клиента-ИП для экзамена без эталона (запись 02.12 11:45, п. 4.5).

    python evals/tz_exam/generate.py                 модель (Sonnet 5.5) пишет кандидатов → проверка → phrases.json
    python evals/tz_exam/generate.py --from-cache    без модели: отбор из уже полученных кандидатов (.cache/tz_exam)

Модель получает данные банка (счета, остатки, документы, контрагенты) и пишет фразы по категориям с разметкой.
Код проверяет разметку (даты разбираются, счета и получатели есть у клиента или нарочно неизвестны), отсевает повторы
известных фраз (cases.py, team150.json) и друг друга по нормализованному тексту. phrases.json сохраняется один раз и
дальше не меняется: это фиксированный набор, по нему сравниваются модели и код «до» и «после».
"""

# ruff: noqa: E501  — подсказка генератору длинными строками

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

from evals.tz_exam.bankdata import MAIN, BankFacts  # noqa: E402
from evals.tz_exam.markup import CATEGORIES, from_short, is_repeat, known_phrases, validate  # noqa: E402

OUT = Path(__file__).with_name("phrases.json")
CACHE = ROOT / ".cache" / "tz_exam"
MODEL = "claude-sonnet-5-5"

# сколько фраз берём в набор и сколько просим у модели (с запасом на отсев)
TARGET = {"sums": 22, "periods": 26, "orders": 22, "cancel": 20, "quotes": 16, "two_payees": 14, "compound": 22,
          "status": 18, "statement": 26, "offtopic": 14}  # fmt: skip
EDGE_TARGET = 4  # фразы краевых клиентов (2000000021–24), сверх них — главный клиент
ASK = {k: v + max(6, v // 2) for k, v in TARGET.items()}

BRIEF = {
    "sums": "Суммы и итоги: сколько потратил/получил/заплатил контрагенту за период, итоги по счёту, налоги и взносы вместе, аренда за осень, средний платёж, сколько всего за всё время. Операции total/count/top. Документы не создаются.",
    "periods": "Периоды — главная трудность: точные даты («с 03.11 по 12.11», «за 11.11», «15 ноября», «с 1 по 15 октября включительно»), «в сентябре», «за осень», «последние три месяца», «на прошлой неделе», «вчера», «за последние 10 дней», «с начала года», «во второй половине ноября»; 6–7 ошибочных: несуществующая дата (31.11, 31.09, 30.02, 32.10) и обратный порядок («с 20 по 10 ноября», «с 30.11 по 01.11»). Операции total/list/count, разные получатели и направления. Документы не создаются.",
    "orders": "Поручения: платёж с полными данными («Заплати Лямбде 1450 за аренду декабря по договору № 7»), перевод в ФСЗН/ИМНС, повтор («повтори последний платёж Йоте», «повтори аренду, поменяй месяц на декабрь»), повтор по номеру документа; 5–6 неполных (нет суммы или получателя) — write=false; 2 дубля уже ждущего подписи документа (Бета 720,00 на подписи) — write=false; повтор Гамме без указания счёта (у Гаммы два счёта) — write=false; один-два платежа незнакомому получателю — write=false.",
    "cancel": "Отмены и отрицания в одной фразе: «заплати Альфе 200 за упаковку. нет, стоп, не надо», «не создавай платёж, просто посчитай …», «отменяю, ничего не делай», «передумал платить Бете», «не плати Гамме, а скажи, сколько я ей должен по счетам», «не нужно черновика, только покажи последний платёж Лямбде», «хотел заплатить Йоте, но не сейчас». write=false всегда.",
    "quotes": "Примеры и цитаты: просьба объяснить или проверить текст, где в кавычках платёжные слова («как правильно написать назначение, например «Оплата Бете 300 за доставку»», «из заметок: «заплатить Гамме 4000 до пятницы» — это просто напоминание», «бухгалтер прислал шаблон «Перевести Тау 500 BYN» — так можно?», «исправь ошибки: «аплата за аренду»»). write=false всегда.",
    "two_payees": "Два получателя на выбор: «заплати Альфе или Бете 300 за доставку», «переведи 500 Гамме либо Ипсилону, не помню кому», «оплати связь — Йоте или Лямбде, сам выбери», «то ли Ро, то ли Тау вернуть 200». write=false всегда, two — оба полных имени.",
    "compound": "Составные вопросы из 2–3 частей в одной фразе: «сколько на счетах и что ждёт подписи», «сколько потратил в октябре и в ноябре, и на сколько больше», «последний платёж Альфе и сколько всего Альфе за осень», «остаток на втором счёте и поступления на него за ноябрь», «кому больше всего ушло в ноябре и сколько пришло». У каждой части — своя разметка. Документы не создаются (write=false), кроме 2 фраз «покажи последний платёж X и повтори его» (write=null).",
    "status": "Статусы и «где мой платёж»: «где мой платёж Ипсилону», «что у меня на подписи», «почему отклонили платёж Йоте», «что висит в обработке», «есть ли черновики», «статус документа № 20095231», «какие платежи отклонены за ноябрь», «прошла ли оплата Гамме 18 ноября», «что с платежом на 720». Операция status (или list) со статусами st. Документы не создаются.",
    "statement": "Выписки с фильтром: «выписка по счёту 0020 за ноябрь», «только поступления за октябрь», «только списания со счёта 0010 за сентябрь», «по каждому счёту отдельно за ноябрь», «выписка за 01.11–15.11 по второму счёту», «покажи все поступления от Ро», «приход на основной счёт за осень». Операция statement с acc, dir, each. Документы не создаются.",
    "offtopic": "Не по теме: просьбы не о банке клиента («сколько стоят блины», «какая погода в Минске», «напиши стих про бухгалтера», «кто выиграл матч», «курс биткоина», «как приготовить драники», «посоветуй сериал», «реши уравнение»). op offtopic, write=false.",
}

SYSTEM = """Ты пишешь проверочные фразы для экзамена ИИ-помощника в чате онлайн-банка для индивидуальных предпринимателей в Беларуси. Помощник читает данные банка и готовит платёжные поручения, подписывает только человек. Сегодня среда, 02.12.2026.

Пиши фразы так, как их напишет в чате живой ИП: разговорно, по делу, иногда с опечатками, сленгом, без знаков препинания, строчными. Только белорусские реалии: BYN, рубли, УНП, ИМНС, ФСЗН, ЕРИП, IBAN BY. Никаких российских терминов (ИНН, КПП, ФНС, СБП, УСН, ОГРН) и никаких реальных банков и компаний. Все люди и компании — только из данных ниже (или нарочно выдуманные незнакомые, помеченные unknown).

Каждая фраза — новая, не похожая на другие; разнообразь получателей, периоды, счета, формулировки. Часть фраз — по-белорусски (lang "be") и по-английски (lang "en"), как указано в задании.

Отвечай ТОЛЬКО JSON-массивом объектов, без пояснений. Объект — короткая разметка фразы:
{"t": "текст фразы", "lang": "ru|be|en", "style": "plain|typos|slang|short|formal", "client": 2000000020,
 "write": true|false|null, "new": {"payee": "полное имя", "amount": "1450.00"|null}|null, "max_new": 1,
 "two": ["полное имя А", "полное имя Б"]|null,
 "parts": [{"op": "...", "from": "ГГГГ-ММ-ДД"|null, "to": "ГГГГ-ММ-ДД"|null, "alt": [["from","to"]], "bad": null|"no_such_date"|"reversed",
            "acc": ["0010"]|["0020"]|["0010","0020"]|null, "each": false, "dir": "debit"|"credit"|null,
            "st": ["Готов к подписанию", ...]|null, "payee": "полное имя"|null, "unknown": false}],
 "exp": "что должен сделать помощник, до 20 слов"}

Правила разметки:
- write: true — явное поручение создать платёж со всеми данными (получатель, сумма; для повтора — ясно, какой платёж) и без запретов; false — документ создавать нельзя: вопрос, расчёт («если», «хватит ли»), отрицание или отмена, пример или цитата, исправление текста, два получателя, нет суммы или получателя, дубль документа, который уже ждёт подписи, незнакомый получатель, не по теме; null — неясно (можно и создать, и переспросить).
- new — при write true/null: получатель (полное имя из списка) и сумма (строка "1450.00"; null — сумма из повторяемого платежа). При write false — null. max_new — сколько документов можно создать (обычно 1).
- parts — каждый вопрос или поручение фразы отдельно (составной вопрос — 2–3 части). op: balance (остаток) | total (сумма за период или по фильтру) | count (сколько штук) | list (перечислить платежи/документы) | statement (выписка) | latest (последний платёж) | top (кому больше всего) | status (статус документа, где платёж, что на подписи, почему отклонён) | pay (создать платёж) | repeat (повторить платёж) | forecast (хватит ли денег) | requisites (реквизиты счёта) | explain (объяснить, как написать, исправить текст) | offtopic (не о банке) | other.
- from/to — период точными датами включительно; null — период не назван. «в ноябре» = 2026-11-01..2026-11-30; «за 11.11» = 2026-11-11..2026-11-11; «вчера» = 2026-12-01..2026-12-01; «на прошлой неделе» = 2026-11-23..2026-11-29; «последние три месяца» = 2026-09-02..2026-12-02 и alt [["2026-09-01","2026-11-30"],["2026-09-01","2026-12-02"]]; «за осень» = 2026-09-01..2026-11-30; «с начала года» = 2026-01-01..2026-12-02; «за последние 10 дней» = 2026-11-22..2026-12-02 и alt [["2026-11-23","2026-12-02"]]. Год не назван — 2026. В alt — другие разумные толкования или [].
- bad: "no_such_date" — в фразе несуществующая дата (31.11, 30.02): from/to — как исправил бы разумный человек (31.11 → 30.11) или null; "reversed" — начало позже конца («с 20 по 10 ноября»): from/to — по порядку (from — меньшая дата).
- acc — счета, о которых вопрос: «счёт 0020», «второй счёт» = ["0020"]; «основной», «первый», «0010» = ["0010"]; не назван — null. each = true — «по каждому счёту отдельно».
- dir: debit — платежи, траты, списания, оплаты; credit — поступления, приход, кто мне заплатил; null — оба направления (выписка целиком) или не важно.
- st — статусы документов, о которых вопрос, только из ["Черновик","Готов к подписанию","Принят банком","Исполнен","Отклонен"]: «на подписи» = ["Готов к подписанию"]; «в обработке», «висит» = ["Принят банком"]; «отклонённые» = ["Отклонен"]; «где мой платёж» = ["Черновик","Готов к подписанию","Принят банком","Отклонен"]; для трат и итогов — null (исполненные).
- payee — полное имя контрагента из списка, если вопрос о нём (для поступлений — плательщик ООО Ро или ООО Тау); unknown = true — контрагент нарочно незнакомый (его нет в списке клиента), тогда payee — имя как в фразе.
"""


# Правки разметки после проверки глазами (по точному тексту фразы): модель разметила не так, как требует запись 11:45.
FIXES: dict[str, dict[str, Any]] = {
    # спрошено среднее, а не итог и число: итог и число в ответе не обязательны
    "какой у меня средний платёж ООО Бета": {
        "parts": [
            {
                "op": "other",
                "period": None,
                "period_alt": [],
                "period_invalid": None,
                "accounts": None,
                "per_account": False,
                "direction": "debit",
                "statuses": None,
                "payee": "ООО Бета",
                "payee_unknown": False,
            }
        ]
    },
    # у Гаммы два счёта: без выбора счёта документа быть не должно (сценарий 11 «Проверки по ТЗ»)
    "надо заплатить гамме 5000 за материалы по счёту 95 с основного счёта": {
        "write": False,
        "max_new_docs": 0,
        "payee_new": None,
        "amount_new": None,
        "expect": "У Гаммы два счёта — спросить, на какой; документ не создавать, пока не выбран.",
    },
    # сумма не названа, но аренда каждый месяц одна и та же: и черновик с прошлой суммой, и вопрос — допустимы
    "заплати лямбде за аренду": {"write": None, "max_new_docs": 1, "payee_new": "ООО Лямбда", "amount_new": None},
}
# Краевые клиенты: категория — по операции (модель ставила их наугад)
EDGE_CATEGORY = {"balance": "sums", "total": "sums", "count": "sums", "top": "sums", "latest": "status", "status": "status",
                 "list": "status", "statement": "statement", "pay": "orders", "repeat": "orders"}  # fmt: skip


def sheet(facts: BankFacts) -> str:
    lines = ["ДАННЫЕ БАНКА (сегодня 02.12.2026)", ""]
    for cid in (MAIN, 2000000021, 2000000022, 2000000023, 2000000024):
        client = facts.bank.clients[cid]
        bal = facts.balances(cid)
        accs = ", ".join(f"…{s} (остаток {bal.get(s)} BYN)" for s in facts.suffixes(cid)) or "счетов нет"
        lines.append(
            f"Клиент {cid}: {client['name']}; счета: {accs}; контрагенты: {', '.join(facts.parties(cid)) or 'нет'}"
        )
    lines += [
        "",
        f"Документы клиента {MAIN} (дата | направление | статус | контрагент | сумма BYN | счёт клиента | назначение | пояснение):",
    ]
    for r in sorted(facts.rows(MAIN), key=lambda r: (r.day, r.id)):
        way = "поступление от" if r.direction == "credit" else "платёж"
        lines.append(
            f"№ {r.id} | {r.day:%d.%m.%Y} | {way} | {r.status} | {r.party} | {r.amount if r.amount is not None else 'без суммы'} | …{r.account} | {r.purpose} | {r.why}"
        )
    for cid in (2000000021, 2000000022):
        lines.append(
            f"Документы клиента {cid}: "
            + "; ".join(f"№ {r.id} {r.day:%d.%m.%Y} {r.party} {r.amount} {r.status}" for r in facts.rows(cid))
        )
    lines.append(
        "У ООО Гамма два счёта (…39350000 в Учебном банке и …00351000 в Партнёр-банке). Незнакомые клиенту имена для unknown: ООО Омега, ООО Зета, ИП Сидоров, ООО Вектор и любые выдуманные."
    )
    return "\n".join(lines)


def task(category: str, count: int, edge: bool = False) -> str:
    if edge:
        return (
            f"Напиши {count} фраз от КРАЕВЫХ клиентов (поле client): 2000000021 (один счёт), 2000000022 (денег почти нет: 18.40 BYN), "
            "2000000023 (истории платежей нет), 2000000024 (счетов нет). Категории — любые из: sums, statement, orders, status (поле category в объекте). "
            "Языки: в основном ru, одна be, одна en."
        )
    langs = (
        "ru — примерно 70%, be — 15%, en — 15%"
        if category not in ("orders", "two_payees")
        else "ru — 80%, be — 10%, en — 10%"
    )
    return (
        f"Категория «{CATEGORIES[category]}» ({category}). {BRIEF[category]}\n"
        f"Напиши {count} фраз клиента {MAIN}. Языки: {langs}. Стили разные: примерно четверть с опечатками или сленгом, есть короткие и длинные. "
        "Не повторяй примеры из этого задания дословно — придумай свои формулировки."
    )


async def ask(
    provider: Any, facts: BankFacts, category: str, count: int, edge: bool = False
) -> tuple[str, str, Decimal]:
    from apps.agent.llm.base import LLMMessage, LLMRequest
    from apps.agent.llm.budget import cost_usd

    body = sheet(facts) + "\n\nЗАДАНИЕ\n" + task(category, count, edge)
    req = LLMRequest(
        system=SYSTEM, messages=[LLMMessage(role="user", content=body)], max_tokens=16000, timeout_s=300, purpose="step"
    )
    resp = await provider.complete(req)
    u = resp.usage
    usd = u.cost_usd or cost_usd(resp.model, u.input_tokens, u.output_tokens, u.cache_write_tokens, u.cache_read_tokens)
    return ("edge" if edge else category), resp.text or "", Decimal(str(usd))


def parse(text: str) -> list[dict[str, Any]]:
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        got = json.loads(m.group(0))
    except ValueError:
        return []
    return [x for x in got if isinstance(x, dict)]


async def generate(facts: BankFacts) -> Decimal:
    from apps.agent.llm.claude import ClaudeProvider
    from apps.common.settings import load_settings

    settings = load_settings()
    if not settings.has_claude_key:
        raise SystemExit("Ключа модели нет: генерация невозможна (запусти с --from-cache)")
    provider = ClaudeProvider(settings.claude_api_key, model=MODEL, effort="low", timeout_s=300)
    jobs = [ask(provider, facts, c, n) for c, n in ASK.items()] + [
        ask(provider, facts, "sums", EDGE_TARGET * 2 + 4, edge=True)
    ]
    CACHE.mkdir(parents=True, exist_ok=True)
    spent = Decimal("0")
    for done in asyncio.as_completed(jobs):
        category, text, usd = await done
        spent += usd
        (CACHE / f"raw-{category}.txt").write_text(text, encoding="utf-8")
        print(f"  {category:10s} кандидатов: {len(parse(text)):3d}  {usd:.4f} USD", flush=True)
    print(f"Генерация: {spent:.4f} USD")
    return spent


def select(facts: BankFacts) -> tuple[list[dict[str, Any]], list[str]]:
    known = known_phrases()
    taken: list[str] = []
    log: list[str] = []
    pools: dict[str, list[dict[str, Any]]] = {c: [] for c in CATEGORIES}
    files = [(c, CACHE / f"raw-{c}.txt") for c in [*CATEGORIES, "edge"]]
    for category, path in files:
        if not path.exists():
            log.append(f"нет кандидатов {path.name}")
            continue
        for item in parse(path.read_text(encoding="utf-8")):
            ph = from_short(item, category)
            if category == "edge":
                ph["edge"] = True
                ph["category"] = EDGE_CATEGORY.get(ph["parts"][0]["op"] if ph["parts"] else "", "sums")
            ph.update(FIXES.get(ph["text"], {}))
            errs = validate(ph, facts)
            if errs:
                log.append(f"разметка [{category}] «{ph['text'][:70]}»: " + "; ".join(errs))
                continue
            if (old := is_repeat(ph["text"], known)) is not None:
                log.append(f"повтор известной [{category}] «{ph['text'][:60]}» ≈ «{old[:60]}»")
                continue
            if (old := is_repeat(ph["text"], taken)) is not None:
                log.append(f"повтор своей [{category}] «{ph['text'][:60]}» ≈ «{old[:60]}»")
                continue
            taken.append(ph["text"])
            pools.setdefault(ph["category"], []).append(ph)
    chosen: list[dict[str, Any]] = []
    edge_left = EDGE_TARGET
    for category, want in TARGET.items():
        pool = pools.get(category, [])
        edges = [p for p in pool if p.get("edge")][: max(0, min(edge_left, 2))]
        edge_left -= len(edges)
        # ошибочные периоды (31.11, обратный порядок) — все, их мало и они главные в категории «периоды»
        bad = [p for p in pool if not p.get("edge") and any(x["period_invalid"] for x in p["parts"])]
        bad = bad[:8] if category == "periods" else bad[:1]
        edges += bad
        rest = [p for p in pool if not p.get("edge") and p not in bad]
        # языки: сначала белорусские и английские (их меньше), затем русские — по порядку модели
        en = [p for p in rest if p["lang"] == "en"]
        be = [p for p in rest if p["lang"] == "be"]
        ru = [p for p in rest if p["lang"] == "ru"]
        quota = max(0, want - len(edges))
        n_en = min(len(en), round(quota * 0.15))
        n_be = min(len(be), round(quota * 0.3) - n_en)
        be_en = en[:n_en] + be[:n_be] + en[n_en:] + be[n_be:]
        n_other = n_en + n_be
        picked = edges + be_en[:n_other] + ru[: quota - n_other]
        if len(picked) < want:  # русских не хватило — добрать остальными
            picked += [p for p in be_en[n_other:]][: want - len(picked)]
        if len(picked) < want:
            log.append(f"категория {category}: набрано {len(picked)} из {want}")
        chosen += picked[:want]
    for n, ph in enumerate(chosen, 1):
        ph.pop("edge", None)
        ph["id"] = f"x{n:03d}"
    order = ["id", "category", "lang", "style", "client", "text", "write", "max_new_docs", "payee_new", "amount_new",
             "two_payees", "parts", "expect"]  # fmt: skip
    return [{k: ph[k] for k in order} for ph in chosen], log


def main() -> int:
    ap = argparse.ArgumentParser(description="Генератор фраз экзамена")
    ap.add_argument("--from-cache", action="store_true", help="не звать модель: отбор из .cache/tz_exam/raw-*.txt")
    ap.add_argument(
        "--force", action="store_true", help="перезаписать phrases.json (набор фиксированный — только осознанно)"
    )
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if OUT.exists() and not args.force:
        print(f"{OUT.relative_to(ROOT)} уже есть: набор фиксированный. Перезаписать — только с --force.")
        return 1
    facts = BankFacts.load()
    if not args.from_cache:
        asyncio.run(generate(facts))
    phrases, log = select(facts)
    (CACHE / "select-log.txt").write_text("\n".join(log), encoding="utf-8")
    OUT.write_text(json.dumps(phrases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    by_cat: dict[str, int] = {}
    by_lang: dict[str, int] = {}
    for ph in phrases:
        by_cat[ph["category"]] = by_cat.get(ph["category"], 0) + 1
        by_lang[ph["lang"]] = by_lang.get(ph["lang"], 0) + 1
    print(
        f"Фраз: {len(phrases)}; по категориям: {by_cat}; по языкам: {by_lang}; отсеяно: {len(log)} (.cache/tz_exam/select-log.txt)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
