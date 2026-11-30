"""Английская просьба — русскими словами дела, только для распознавания (живой круг карты покрытия, c1).

Модель понимает английский сама, но операции записи открывает код — по словам человека. По-английски он их не узнавал, и
модель честно отвечала «I can't block a card from this chat». Здесь слова дела («block», «overdraft», «early repayment»)
заменяются русскими: по такой записи работают те же признаки, что и для русской речи. Модель и человек видят исходную
реплику; имена, суммы и номера не меняются.
"""

# ruff: noqa: E501  — длинные строки: словарь

from __future__ import annotations

import re

COMMON = frozenset(
    "the a an my your our i im id ive to for please pay can could would you is are of and need want like this that with how much show from on in it me we do does hi hello "
    "what when where which who there have has been will be at as by or if every "
    "cancel draft send transfer payment account balance card loan block money invoice show change open sign".split()
)


def is_english(text: str) -> bool:
    """Реплика по-английски: латиница и хотя бы два разных служебных слова. «zaplati kovalevu 100» — транслит, не он."""
    if not text or len(re.findall(r"[a-z]", text, re.IGNORECASE)) < 4 * max(len(re.findall(r"[а-яёіў]", text, re.IGNORECASE)), 1):
        return False
    words = re.findall(r"[a-z']+", text.lower().replace("’", "'"))
    return len({w.replace("'", "") for w in words} & COMMON) >= 2


# порядок важен: сначала обороты, потом слова
_RULES: tuple[tuple[str, str], ...] = (
    (r"i['’]?d like you to|i need you to|i want you to", "пожалуйста"),
    (r"i['’]?d like to|i would like to|i['’]?d like|i would like|i want to|i want|i wish to", "хочу"),
    (r"i need to|i have to|i must|i need", "нужно"),
    (r"(?:could|can|would) you(?: please)?(?: help me(?: to| with)?)?|please|kindly", "пожалуйста"),
    (r"make sure (?:that )?(?:you )?", ""),
    # вопрос и показ — раньше дел: «I need to know when…», «show me my cards», «how much do I owe» записи не открывают
    (r"(?:let me know|tell me|i(?:['’]d| would) like to know|нужно know|нужно find out|find out|know|check|look up|verify)", "узнать"),
    (r"is it possible(?: for me)? to|am i able to|can i", "возможно"),
    (r"show me|show|display|give me a list of", "покажи"), (r"see|view|look at|have a look at", "посмотреть"), (r"compare", "сравнить"),
    (r"how much(?: is| are| do| does| did| will| would)?", "сколько"), (r"what(?:['’]s| is| are| was| were)?", "какой"), (r"which", "какие"), (r"when(?:['’]s| is)?(?= (?:it|is|the|my|do|will|are|i))", "когда"),
    (r"do(?:n['’]?t| not)|does(?:n['’]?t| not)|never", "не"), (r"exchange rate|usd rate|rate", "курс"),
    # кредит
    (r"(?:make |do )?(?:an )?early repayment(?: on| of| for)?(?: my| the)?(?: business)? loan", "внести досрочно по кредиту"),
    (r"(?:repay|pay off|pay back|settle)\s+(?:it|(?:my|the)(?:\s+\w+)?\s+loan)\s+early", "погасить досрочно кредит"),
    (r"early repayment", "внести досрочно"), (r"repay|pay off|pay back", "погасить"), (r"\bearly\b", "досрочно"),
    (r"in full|fully|completely|entirely", "полностью"),
    (r"(?:my |the )?(?:monthly )?payment (?:goes down|gets smaller|becomes smaller|is lower|lower)|(?:lower|reduce|decrease|smaller)\s+(?:my |the )?monthly payment", "платёж стал меньше"),
    (r"shorter term|shorten (?:my |the )?term|finish (?:it )?(?:earlier|sooner)", "сократить срок"),
    (r"next payment", "ближайший платёж"), (r"take (?:out )?(?:a|the) (?:\w+ )?loan|get (?:a|the) (?:\w+ )?loan|apply for (?:a|the) (?:\w+ )?loan", "взять кредит"),
    (r"loans?|credit", "кредит"),
    # овердрафт, депозит, валюта
    (r"overdraft limit|overdraft", "овердрафт"), (r"increase|raise|lift|boost", "увеличить"), (r"decrease|reduce|lower", "уменьшить"),
    (r"(?:put|place|move|deposit)\s+(?:it|them|(?:\S+\s+){1,4}?)\s*(?:into|on|in)\s+(?:a|the|my)\s+deposit(?: account)?", "положить на депозит"),
    (r"open (?:a|an) (?:new )?(?:term )?deposit(?: account)?", "открыть депозит"), (r"deposit account|term deposit|deposits?", "депозит"), (r"with interest|at interest", "под проценты"),
    (r"exchange|convert", "обменять"), (r"buy|purchase", "купить"), (r"sell", "продать"), (r"u\.?s\.? dollars?|dollars?|bucks|usd", "долларов"), (r"euros?|eur", "евро"),
    # справки, карты, пакет
    (r"official (?:certificate|letter|paper|document)(?: from the bank)?|certificates?|bank reference", "справка"),
    (r"(?:showing|confirming|about|of)\s+(?:the |my )?(?:current )?balance(?: on| of)?", "об остатке"), (r"turnover", "об оборотах"), (r"no debts?|absence of debt", "об отсутствии задолженности"),
    (r"unblock|unfreeze", "разблокировать"), (r"blocked|block|freeze", "заблокировать"), (r"lost|misplaced", "потерял"), (r"stolen|stole", "украли"),
    (r"order (?:a )?new (?:business )?card|get a (?:new )?(?:business )?card|new (?:business )?card", "оформить новую карту"),
    (r"personal card|my own card|private card", "личную карту"), (r"business cards?|bank cards?|debit cards?|cards?", "карту"), (r"daily limit|spending limit|limit", "лимит"),
    (r"(?:switch|change|move|upgrade|go over) to", "перейти на"), (r"service (?:package|plan)|tariff plan|package|tariff|service plan", "пакет услуг"),
    # зарплата, налоги, счета
    (r"pay (?:the |my )?(?:salaries|salary|wages|payroll)|pay out (?:the )?(?:salaries|wages)", "выплатить зарплату"), (r"salaries|salary|wages|payroll", "зарплату"),
    (r"(?:my |the |our )?(?:workers|employees|staff|team)", "работникам"),
    (r"same (?:amount )?as (?:last|the previous) month|as (?:last|the previous) month|like last month", "как в прошлом месяце"),
    (r"same (?:amount )?(?:and (?:the )?same purpose )?as (?:before|last time)|as before|as last time|like last time|same amount", "как в прошлый раз"),
    (r"repeat|redo", "повтори"), (r"my last payment(?: to)?|last payment(?: to)?|previous payment(?: to)?", "последний платёж"),
    (r"fszn contributions?|social (?:security|insurance) contributions?|fszn", "взносы в ФСЗН"), (r"contributions?", "взносы"), (r"income tax", "подоходный налог"), (r"tax(?:es)?", "налог"),
    (r"issue (?:an |the )?invoice(?: to| for)?|send (?:an |the )?invoice(?: to)?|invoice (?:my )?(?:client|customer)|bill (?:my )?(?:client|customer)", "выставить счёт клиенту"),
    (r"pay (?:all (?:of )?(?:them|the|my)?|them all)(?:\s+(?:supplier )?(?:invoices|bills))?(?: at once)?", "оплатить разом все счета"), (r"all of them at once|all at once", "разом все"),
    (r"supplier invoices|unpaid invoices|invoices|bills", "счета поставщиков"), (r"invoice|bill", "счёт"), (r"due by this friday|due this friday|by friday|by this friday", "до этой пятницы"),
    (r"reconcile|reconciliation", "сверь расчёты"), (r"who owes (?:me|us)|who (?:hasn['’]?t|has not) paid|debtors", "кто мне должен"),
    # регулярный платёж, напоминание, правило
    (r"on (?:the )?day (\d{1,2})(?: of)?|on the (\d{1,2})(?:st|nd|rd|th)?(?: of| day of)?", r"\1\2 числа"),
    (r"every month|each month|monthly|per month", "каждый месяц"), (r"every week|weekly|each week", "каждую неделю"), (r"standing order|recurring payment|regular payment|automatic payment", "регулярный платёж"),
    (r"remind me(?: to)?", "напомни"), (r"set (?:up )?a reminder(?: to)?", "поставь напоминание"), (r"tomorrow", "завтра"),
    (r"warn me|alert me|notify me", "предупреждай"), (r"whenever|every time|each time|always", "всегда если"),
    (r"(?:would |will )?leave(?:s)? (?:me )?(?:with )?less than|(?:drops?|falls?|goes) below|left with less than", "останется меньше"), (r"less than", "меньше"), (r"after (?:a|any|every|the) payment", "после платежа"),
    # документы, человек из банка
    (r"cancel|delete|withdraw|call off", "отмени"), (r"draft", "черновик"), (r"documents?|docs?", "документ"), (r"(?:no\.?|number|#|nr\.?)\s*(?=\d)", "№ "), (r"status", "статус"), (r"unsigned|not signed|не signed", "неподписанный"),
    (r"(?:a |the )?(?:live|real|actual) (?:person|human|agent|operator|employee)|(?:a )?human(?: operator| agent)?|bank employee|someone (?:from|at) the bank|an operator|operator", "живого человека из банка"),
    (r"connect me(?: with| to)?|put me through(?: to)?", "соедини меня с"), (r"(?:talk|speak) (?:to|with)", "поговорить с"),
    (r"export|download", "выгрузи"), (r"statement", "выписка"), (r"how much money|balance", "остаток"),
    # получатель
    (r"add (?:a )?(?:new )?(?:recipient|payee|beneficiary|counterparty)", "добавь нового получателя"), (r"recipient|payee|beneficiary|counterparty", "получатель"), (r"supplier|vendor", "поставщик"),
    (r"(?:bank|account|payment) details|account number|requisites", "реквизиты"),
    # деньги
    (r"send me", "пришли мне"), (r"move|transfer|wire|send", "перевести"), (r"(?:make|do) (?:a|the) payment", "сделать платёж"), (r"\bpay\b", "заплатить"), (r"payments?", "платёж"),
    (r"from my (?:business )?account|from the account", "со счёта"), (r"(?:to|on|onto) my", "на мою"), (r"on (?:the |my )?account|to (?:the |my )?account", "на счёте"), (r"(?:current |business )?account", "счёт"),
    (r"roubles?|rubles?|byn", "рублей"), (r"\bto (?=\d)", "до "), (r"\bfor\b", "за"), (r"\bif\b", "если"), (r"\bwhen\b", "когда"), (r"\bto myself\b", "себе"),
)
_COMPILED = tuple((re.compile(r"(?<![A-Za-z])(?:" + rx + r")(?![A-Za-z])" if not rx.startswith(r"\b") else rx, re.IGNORECASE), ru) for rx, ru in _RULES)


def low_of(text: str) -> str:
    """Запись для распознавания: английская реплика — словами дела, остальные — как обычно."""
    from apps.agent.core.references import spoken

    if is_english(text):
        return spoken(gloss(text))
    if not re.search(r"[а-яё]", text or "", re.IGNORECASE) and re.search(r"[a-z]{3}", text or "", re.IGNORECASE):
        from apps.agent.tools.payee_match import to_cyrillic

        return f"{spoken(text)} {spoken(to_cyrillic(text.lower()))}"
    return spoken(text)


def gloss(text: str) -> str:
    """Та же просьба, где слова дела — русские. Незнакомые слова остаются как есть."""
    out = (text or "")[:1500]
    for rx, ru in _COMPILED:
        out = rx.sub(lambda m, ru=ru: f" {m.expand(ru) if chr(92) in ru else ru} ", out)
    return re.sub(r"\s+", " ", out).strip()
