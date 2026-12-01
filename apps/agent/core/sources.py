"""«Сколько денег на счёте и откуда ты это знаешь?» — одна строка под ответом: какие данные банка для него прочитаны.

Источник называет код по шагам этого ответа: что модель «знает» сама, здесь не бывает (docs/03, принцип 3).
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

_KNOW = (
    r"(?:откуда|адкуль|из\s+каких\s+данных|на\s+основании\s+чего|на\s+ч[её]м\s+основан\w*)(?:\s+(?:ты|вы|тебе|вам|у\s+тебя|у\s+вас|это|эти|этот|такие|такая|все|вс[её]|гэта|такія|данные|цифры|числа|сумма|суммы|"
    r"информация|лічбы|известно|вядома)){0,5}(?:\s+(?:знаешь|знаете|взял[аи]?|взяли|бер[её]шь|бер[её]те|берутся|взялись|взялась|получил[аи]?|узнал[аи]?|ведаеш|ведаеце|узяў|узялі|известно|вядома))?"
    r"(?:\s+(?:это|вс[её]|такое|такие|цифры|данные|числа|гэта))?"
)
# хвост вопроса: «…, и откуда ты это знаешь?»; слово «знаешь/взял/данные» обязательно: «откуда комиссия» — другой вопрос
TAIL_RE = re.compile(r"(?i)(?:[\s,.;:!?—–-]+(?:и|а|да|плюс|ещ[её]|заодно|скажи(?:те)?|объясни(?:те)?|и\s+скажи(?:те)?|и\s+объясни(?:те)?)){0,3}[\s,.;:!?—–-]+(?P<ask>" + _KNOW + r")[\s?!.]*$")
MEAN_RE = re.compile(r"(?i)знаешь|знаете|взял|берешь|берёшь|берёте|берете|берутся|получил|узнал|известно|вядома|ведаеш|ведаеце|узяў|узялі|данн|цифр|числа|основан|информац|лічбы")
EN_TAIL_RE = re.compile(r"(?i)[\s,.;:!?—–-]+(?:and\s+)?how\s+do\s+you\s+know(?:\s+(?:that|this|it))?[\s?!.]*$")


def take(run: Run) -> None:
    """Снять с реплики «…и откуда ты это знаешь?»: сам вопрос разбирается без него, строка об источнике — под ответом."""
    if run.request.option_id or run.direct is not None:
        return
    text = run.raw_message or run.message
    m = TAIL_RE.search(text) or EN_TAIL_RE.search(text)
    if m is None or len(text[: m.start()].strip()) < 6 or (m.re is TAIL_RE and not MEAN_RE.search(m.group("ask"))):
        return
    run.sources_asked = True
    run.said_whole = run.said_whole or run.message  # в журнале — реплика целиком
    cut = text[: m.start()].strip(" ,;—–-")
    run.raw_message = cut
    short = TAIL_RE.search(run.message) or EN_TAIL_RE.search(run.message)
    run.message = run.view.message = run.message[: short.start()].strip(" ,;—–-") if short is not None else cut
    if run.view.human_messages:
        run.view.human_messages[-1] = run.message


def tell(run: Run) -> None:
    """Строка «Из данных банка: остатки, календарь платежей» — по операциям этого хода."""
    if not run.sources_asked or run.error is not None or run.refusal is not None or run.clarification is not None:
        return
    names = []
    for op in [step.operation for step in run.steps if step.status == "ok"] + run.sources_ops:
        name = texts.t_or(f"operations.{op}.title", "")
        if name and name not in names:
            names.append(name)
    if not names or not run.summary_lines:
        return
    what = ", ".join(n[:1].lower() + n[1:] for n in names[:4])
    run.after_lines.append(texts.t("sources.line", what=what))
