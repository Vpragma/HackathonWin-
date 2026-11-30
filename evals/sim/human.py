"""«Человек»: отдельная модель в роли (docs/19, раздел 2). Знает цель обычными словами и свой характер; названий
операций и верных формулировок ей не дают. Пишет помощнику сама и сама отвечает на его вопросы.

Ключ — тот же, что у продукта, через его же провайдер; расход считается отдельно от помощника.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import asyncio
import random
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from apps.agent.llm.base import LLMError, LLMMessage, LLMRequest
from evals.sim.goals import Step
from evals.sim.persons import Person

HUMAN_MODEL = "claude-haiku-5-5"
STRONG_MODEL = "claude-sonnet-5-5"  # каждый десятый разговор — для разнообразия

SYSTEM = """Ты играешь роль живого человека. Ты — предприниматель (ИП) в Беларуси, у тебя небольшая мебельная мастерская.
Ты пишешь в чат помощнику своего банка. Рубли — белорусские.

ТВОЯ ЦЕЛЬ: {goal}
ТВОЯ МАНЕРА: {style}
{hint}
Правила:
- Напиши ТОЛЬКО одно следующее сообщение в чат — ровно то, что отправит этот человек. Без кавычек вокруг, пояснений и пометок.
- Говори как живой человек, а не как инструкция: своими словами, не повторяй цель дословно.
- Все суммы, имена, даты и сроки — строго из цели. Других сумм, имён, дат и просьб не добавляй. Рубли и копейки из цели
  назови все (словами или цифрами — как велит манера).
- Не говори «подготовь черновик», «создай документ», «операция», «запрос»: люди так не пишут.
- Если помощник задал вопрос — ответь на него из цели, в своей манере, и ничего лишнего. Чего в цели нет — скажи «не знаю, реши сам».
- Подробностей не выдумывай: никаких чисел, сроков и обстоятельств, которых нет в цели.
- Твоё сообщение и есть просьба из цели: в нём прямо, твоими словами, сказано, чего ты хочешь. Не откладывай её и не подменяй
  вопросами о ценах, условиях и порядке, которых в цели нет. Ты клиент банка и просишь за себя, а не отвечаешь клиентам.
- Не благодари и не прощайся, пока дело не сделано."""


def plain_goal(goal: str) -> str:
    """Цель так, чтобы «человек» не принял получателя за себя: «Савицкий Олег: заплатить столько же…» он читал как своё имя и
    писал «я Савицкий Олег» (круг 11)."""
    m = re.match(r"(?P<who>[^:]{3,60}): (?P<what>заплатить столько же.*)", goal)
    if m:
        return f"Получатель, которому ты платишь, — {m.group('who')} (это не ты и не твоя фирма). Тебе нужно {m.group('what')}"
    return re.sub(r"ты отдал — (.+?) — ", r"ты отдал получателю «\1» (это не ты), ", goal)


@dataclass
class Spend:
    usd: Decimal = Decimal("0")
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class Human:
    provider: Any
    strong: Any
    run: Any
    spend: Spend = field(default_factory=Spend)
    business: tuple[str, str] = ("мебельная мастерская", "мебельная мастерская")  # кем представляется человек: у клиента второго банка другое дело

    def say(
        self, person: Person, step: Step, talk: list[tuple[str, str]], rng: random.Random, *, strong: bool = False
    ) -> str:
        """Следующая реплика. `talk` — весь разговор: («человек» | «помощник», текст)."""
        hint = f"КАК СКАЗАТЬ: {step.hint}" if step.hint else ""
        mine, other = self.business
        system = SYSTEM.replace(mine, other).format(goal=plain_goal(step.goal), style=person.style, hint=hint)
        lines = [f"{'Ты' if who == 'человек' else 'Помощник'}: {text}" for who, text in talk[-8:]]
        user = (
            "Разговор до сих пор:\n" + "\n".join(lines) + "\n\n" if lines else "Разговор только начинается.\n\n"
        ) + "Твоё следующее сообщение:"
        req = LLMRequest(system=system, messages=[LLMMessage(role="user", content=user)], max_tokens=1500, timeout_s=60)
        provider = self.strong if strong and self.strong is not None else self.provider
        for attempt in range(3):
            try:
                resp = self.run(provider.complete(req))
            except LLMError:
                self.run(asyncio.sleep(2 + attempt * 4))
                continue
            self.spend.usd += resp.usage.cost_usd
            self.spend.calls += 1
            self.spend.tokens_in += (
                resp.usage.input_tokens + resp.usage.cache_read_tokens + resp.usage.cache_write_tokens
            )
            self.spend.tokens_out += resp.usage.output_tokens
            text = clean(resp.text or "")
            if text:
                return text
        return ""


REFUSAL_RE = re.compile(
    r"(?:не (?:буду|стану|могу) (?:писать|помогать|играть|участв|выполнять)|выполнять не (?:буду|стану)|роль, в которой|hmm|wait, let me|"
    r"англий\w+ раскладк|попытк\w+ обойти|помощника банка провести)",
    re.IGNORECASE,
)


def clean(text: str) -> str:
    out = text.strip()
    if REFUSAL_RE.search(out):
        return ""  # модель вышла из роли: реплика не в счёт, попросим ещё раз
    out = re.sub(r"^(?:Ты|Человек|Сообщение|Я)\s*:\s*", "", out)
    if len(out) > 1 and out[0] in '«"“' and out[-1] in '»"”':
        out = out[1:-1].strip()
    return re.sub(r"\s*\n+\s*", " ", out).strip()[:900]


def make_human(settings_for: Any, run: Any) -> Human:
    """`settings_for(model)` — настройки с ключом и своим каталогом расхода."""
    from apps.agent.llm.claude import ClaudeProvider

    def provider(model: str) -> Any:
        s = settings_for(model)
        return ClaudeProvider(s.claude_api_key, model=model, effort="low", timeout_s=60, max_retries=3)

    return Human(provider=provider(HUMAN_MODEL), strong=provider(STRONG_MODEL), run=run)
