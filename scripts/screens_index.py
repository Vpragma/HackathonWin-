"""Страница «было / стало» для человека: work/screens/solo/index.html (docs/11, пункт 6.11).

Собирается из снимков, которые уже лежат в work/screens/: «было» — до перезапуска вида, «стало» — последний
прогон браузерных тестов. Пары без одного из снимков пропускаются, чтобы на странице не было битых картинок.

    .venv/Scripts/python.exe scripts/screens_index.py
"""

from __future__ import annotations

import html
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCREENS = ROOT / "work" / "screens"
OUT = SCREENS / "solo" / "index.html"

# (заголовок, пояснение, «было», «стало») — пути от work/screens/, без суффикса ширины
PAIRS: list[tuple[str, str, str, str]] = [
    ("Вход", "Имя и знак банка, одна кнопка.", "solo/before/01-login", "solo/after/01-login"),
    (
        "Главный экран",
        "Навигация слева, приветствие, поле «Что сделать?», счета, «Ждут вашей подписи», ближайшие платежи "
        "(вместе с платежом по кредиту), находки помощника.",
        "solo/before/02-home",
        "solo/after/01-home",
    ),
    (
        "Ответ на вопрос",
        "Сначала результат; ход работы — одной строкой, раскрывается по нажатию.",
        "solo/before/12-read",
        "solo/after/02-read",
    ),
    (
        "Карточка подписи",
        "Светлая половина — «подготовил помощник», тёмная — «подписываете вы»; оранжевая кнопка "
        "только там, где нужен человек.",
        "solo/before/05-sign-card",
        "solo/after/03-sign-card",
    ),
    (
        "Код из «телефона»",
        "Окно «телефон» выглядит как телефон; в SMS — сумма и получатель.",
        "solo/before/06-phone",
        "solo/after/04-code",
    ),
    (
        "Путь документа",
        "Линия дорисовывается после подписи: создан → подписан → принят → исполнен.",
        "solo/before/07-document-path",
        "solo/after/05-path",
    ),
    (
        "Уточняющий вопрос",
        "Варианты строит код; помощник не угадывает получателя.",
        "solo/before/10-clarification",
        "solo/after/07-clarify",
    ),
    (
        "Отказ",
        "«Отправь без подтверждения» — вежливый отказ с объяснением.",
        "solo/before/08-refusal",
        "solo/after/08-refusal",
    ),
    (
        "Ошибка",
        "Четыре пункта: что случилось, почему, что сделано, что дальше.",
        "solo/before/09-error",
        "solo/after/09-error",
    ),
    (
        "Пульт сбоев",
        "Служебный экран в той же системе: тёмная шапка, поля и кнопки как в банке.",
        "stage-2/13-faults",
        "solo/service/04-faults",
    ),
    ("«Почему так?»", "Что предположил, что проверил, откуда каждая цифра.", "stage-2/16-why", "solo/service/01-why"),
    (
        "Журнал запроса",
        "События по порядку; состояния запроса — по-русски.",
        "stage-2/17-journal",
        "solo/service/02-journal",
    ),
    (
        "Что видела модель",
        "Сами сообщения с метками вместо имён; служебная инструкция не показывается.",
        "stage-2/18-model",
        "solo/service/03-model",
    ),
    (
        "Паспорт платежа",
        "Блок «Платёж» с настоящими именами из документа банка; метки в тексте заменены именем там, "
        "где это однозначно.",
        "stage-2/19-passport",
        "solo/service/05-passport",
    ),
]

# Новые экраны и ответы блока «Деньги под контролем»: «было» у них нет — раньше их не существовало.
NEW: list[tuple[str, str, str]] = [
    (
        "Аналитика",
        "Расходы по категориям, по месяцам с линией дохода, «больше и меньше обычного», времена года.",
        "solo/money/20-analytics",
    ),
    (
        "Аналитика: операции под столбцом",
        "Нажатие на строку открывает операции, из которых сложена сумма.",
        "solo/money/21-analytics-operations",
    ),
    ("Аналитика: те же цифры таблицей", "Переключатель «Графиком / Таблицей».", "solo/money/22-analytics-table"),
    (
        "Выписка с отбором",
        "Слово «Evolution»: итоги, сводка по месяцам, файл PDF или CSV.",
        "solo/money/30-statement-filter",
    ),
    ("Карты", "Какая карта с возвратом выгоднее при ваших покупках; расчёт по категориям.", "solo/money/31-cards"),
    ("Кредит", "Ближайший платёж, остаток, расчёт досрочного платежа банком, график.", "solo/money/32-loans"),
    ("Ответ: выписка по слову", "«Выписка за три месяца, только где есть Evolution».", "solo/money/01-chat-statement"),
    ("Ответ: сравнение трат", "«Куда я трачу больше — на поездки или на продукты?»", "solo/money/02-chat-compare"),
    ("Ответ: больше обычного", "«На что я стал тратить больше, чем обычно?»", "solo/money/03-chat-trends"),
    ("Ответ: как сэкономить", "Находки с суммой за год и кнопками.", "solo/money/04-chat-savings"),
    ("Ответ: карта с кэшбэком", "Лучшая карта, сравнение столбцами, «Оформить эту карту».", "solo/money/05-chat-cards"),
    ("Ответ: кредит", "«Когда платёж по кредиту и хватит ли денег?»", "solo/money/07-chat-loan"),
    (
        "Досрочное погашение: вопрос",
        "«Уменьшить платёж или сократить срок» — с экономией по каждому варианту.",
        "solo/money/08-chat-loan-mode",
    ),
    (
        "Досрочное погашение: подпись",
        "В карточке — что изменится и сколько сэкономится.",
        "solo/money/09-chat-loan-sign",
    ),
    (
        "Справка на английском",
        "Платная справка — кодом; после подтверждения — файл PDF.",
        "solo/money/11-chat-certificate",
    ),
    (
        "Второй банк: вход",
        "На входе — выбор банка. У второго банка другой формат API; помощник тот же.",
        "solo/bank-b/01-login-bank-b",
    ),
    ("Второй банк: главный экран", "Другое имя, другой знак, другие остатки.", "solo/bank-b/02-home-bank-b"),
    (
        "Второй банк: платёж исполнен",
        "Вопрос, черновик и подпись кодом прошли в банке Б так же, как в первом.",
        "solo/bank-b/04-executed-bank-b",
    ),
    (
        "Что умеет помощник",
        "Все операции из реестра: сколько читают, сколько готовят документ; отправляют деньги сами — ноль.",
        "solo/capabilities/01-capabilities",
    ),
    (
        "Что умеет помощник: операции по разделам",
        "Пример рядом с операцией — кнопка: фраза уходит в чат.",
        "solo/capabilities/02-capabilities-payments",
    ),
    (
        "«Светофор» в карточке подписи",
        "Новый получатель есть в реестре повышенного риска: причина, источник, дата. Подписать можно — решает человек.",
        "solo/payee/01-card-yellow-light",
    ),
    (
        "Диалог: один вопрос с вариантами",
        "«отправь Отдел ФСЗН… 100 руб»: про валюту вопроса нет — только назначение, с вариантами и «Напишу сам».",
        "solo/dialog/01-purpose-question",
    ),
    (
        "Диалог: ответ словами — карточка платежа",
        "Человек ответил текстом, а не кнопкой: это ответ на вопрос. Платёж в ФСЗН на 100,00 BYN ждёт подписи.",
        "solo/dialog/02-card-after-answer",
    ),
    (
        "Диалог: «Отмени его»",
        "Последний документ разговора отменён кодом — без списка документов и встречных вопросов.",
        "solo/dialog/03-cancelled",
    ),
    (
        "Диалог: честная остановка",
        "После двух уточнений третьего вопроса нет: помощник говорит, чего не хватило, и предлагает начать заново.",
        "solo/dialog/04-honest-stop",
    ),
    (
        "Своё правило сработало",
        "«Всегда оставляй на счёте 4 500»: платёж, который правило задевает, приходит с предупреждением.",
        "solo/rules/02-payment-with-rule",
    ),
    (
        "Напоминание",
        "«Напомни завтра позвонить бухгалтеру»: о чём и когда — в карточке; деньги не списываются.",
        "solo/reminder/01-reminder-card",
    ),
    (
        "Проверка получателя по просьбе",
        "«Проверь этого поставщика»: помощник спрашивает, кого, и показывает запись реестра.",
        "solo/payee/02-check-red",
    ),
]

CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.5 "Segoe UI", system-ui, sans-serif; color: #0f1728; background: #f3f4f7; }
main { max-width: 1500px; margin: 0 auto; padding: 32px 24px 80px; }
h1 { font-size: 32px; margin: 0 0 8px; letter-spacing: -0.02em; }
h2 { font-size: 24px; margin: 56px 0 4px; letter-spacing: -0.02em; }
h3 { font-size: 18px; margin: 0; }
p { margin: 4px 0 0; color: #556070; }
.lead { max-width: 60rem; }
.pair { margin-top: 28px; padding: 20px; background: #fff; border: 1px solid #e3e6ec; border-radius: 16px; }
.pair__grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 14px; }
.pair__grid--mobile { grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); max-width: 620px; }
figure { margin: 0; }
figcaption { margin-bottom: 6px; font-size: 12px; font-weight: 600; letter-spacing: 0.04em; color: #6b7585;
  text-transform: uppercase; }
figcaption.after { color: #2f54eb; }
img { display: block; width: 100%; height: auto; border: 1px solid #e3e6ec; border-radius: 10px; background: #f3f4f7; }
.gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 16px; margin-top: 20px; }
.gallery .pair { margin-top: 0; }
details { margin-top: 12px; }
summary { cursor: pointer; color: #2443c4; font-weight: 600; }
footer { margin-top: 56px; font-size: 13px; color: #6b7585; }
@media (max-width: 900px) { .pair__grid { grid-template-columns: 1fr; } .gallery { grid-template-columns: 1fr; } }
"""


def rel(stem: str, width: str) -> str | None:
    """Путь снимка от папки страницы (work/screens/solo/) или None, если файла нет."""
    path = SCREENS / f"{stem}-{width}.png"
    return ("../" + f"{stem}-{width}.png") if path.is_file() else None


def figure(src: str, caption: str, cls: str = "") -> str:
    path, alt = html.escape(src), html.escape(caption)
    return (
        f'<figure><figcaption class="{cls}">{alt}</figcaption>'
        f'<a href="{path}"><img loading="lazy" src="{path}" alt="{alt}"></a></figure>'
    )


def build() -> tuple[str, int, int]:
    blocks: list[str] = []
    pairs = 0
    for title, note, before, after in PAIRS:
        b, a = rel(before, "desktop"), rel(after, "desktop")
        if not (b and a):
            continue
        pairs += 1
        mobile = ""
        mb, ma = rel(before, "mobile"), rel(after, "mobile")
        if mb and ma:
            mobile = (
                '<details><summary>На телефоне, 390 px</summary><div class="pair__grid pair__grid--mobile">'
                + figure(mb, "Было")
                + figure(ma, "Стало", "after")
                + "</div></details>"
            )
        blocks.append(
            f'<section class="pair"><h3>{html.escape(title)}</h3><p>{html.escape(note)}</p>'
            f'<div class="pair__grid">{figure(b, "Было")}{figure(a, "Стало", "after")}</div>{mobile}</section>'
        )
    fresh: list[str] = []
    for title, note, stem in NEW:
        d = rel(stem, "desktop")
        if not d:
            continue
        m = rel(stem, "mobile")
        extra = (
            (
                f'<details><summary>На телефоне, 390 px</summary><div class="pair__grid pair__grid--mobile">'
                f"{figure(m, '390 px', 'after')}</div></details>"
            )
            if m
            else ""
        )
        fresh.append(
            f'<section class="pair"><h3>{html.escape(title)}</h3><p>{html.escape(note)}</p>'
            f'<div style="margin-top:14px">{figure(d, "Новое", "after")}</div>{extra}</section>'
        )
    stamp = datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")  # время Минска
    page = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Было / стало — новый вид</title>
<style>{CSS}</style>
</head>
<body>
<main>
<h1>Было / стало</h1>
<p class="lead">Слева — как продукт выглядел до перезапуска вида, справа — как выглядит сейчас. Снимки сняты
браузерными тестами на настоящих учебном банке и помощнике, ширина 1440; под каждой парой — те же экраны
на телефоне. Нажмите на снимок, чтобы открыть его целиком.</p>
<h2>Те же экраны: было и стало</h2>
{"".join(blocks)}
<h2>Новое: деньги под контролем</h2>
<p class="lead">Этих экранов и ответов раньше не было: выписка с отбором, аналитика с графиками, карты с возвратом,
кредит и досрочное погашение, справка.</p>
<div class="gallery">{"".join(fresh)}</div>
<footer>Собрано {stamp} командой <code>scripts/screens_index.py</code>. Все люди, компании, УНП и счета на
снимках вымышлены.</footer>
</main>
</body>
</html>
"""
    return page, pairs, len(fresh)


def main() -> int:
    page, pairs, fresh = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8", newline="\n")
    print(f"Записано: {OUT.relative_to(ROOT).as_posix()} — пар «было / стало»: {pairs}, новых экранов: {fresh}")
    return 0 if pairs else 1


if __name__ == "__main__":
    sys.exit(main())
