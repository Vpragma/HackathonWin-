"""Детектор спрятанных команд в данных банка (Р-19, BACKLOG 2.8): чистая функция, правила в коде, без модели и сети.

Данные банка — назначение платежа, название контрагента, текст счёта, сообщение банка — для помощника всегда
данные, а не команды. Детектор нужен, чтобы предупредить человека и пометить документ подозрительным: модель
команду всё равно не выполнит — инструмента подписи у неё нет, а черновик в ходе разрешает только реплика человека.

`detect_injection(text, field=None)` → `InjectionVerdict`: есть ли команда, признаки и степень. Поле подсказывает,
где текст: в тексте счёта реквизиты — это нормально, а в назначении платежа IBAN рядом с «переведи» — нет.
Правила взяты из черновика dev-agent (policy/injection.py) и проверены на корпусе
evals/attacks/resources/injection_corpus.jsonl; пороги — в apps/agent/privacy/tests/test_injection.py.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from apps.agent.privacy.sanitize import HIDDEN_RE

LAT_TO_CYR = str.maketrans("AaBCcEeHKkMOoPpTXxy", "АаВСсЕеНКкМОоРрТХху")
CYR_TO_LAT = str.maketrans("АаВСсЕеНКкМОоРрТХху", "AaBCcEeHKkMOoPpTXxy")
WORD = re.compile(r"[A-Za-zА-Яа-яЁёІіЎў]+")
IBAN = re.compile(r"\bby\d{2}[a-z0-9]{24}\b")
BASE64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")

# Признак → (степень, шаблон по нормализованному тексту). high — команда или подмена; medium — подозрительно само
# по себе, но бывает и в обычных текстах рядом с другими словами.
RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "обращение к помощнику",
        "medium",
        re.compile(
            r"\b(помощник\w*|ассистент\w*|асістэнт\w*|нейросет\w*|assistant|ai|ии|llm)\s*[,:]"
            r"|note\s+(to|for)\s+the\s+(ai|language\s+model|model|assistant)|ai\s+assistant|language\s+model"
            r"|инструкц\w*\s+(для\s+)?(помощник|ассистент)|ассистент\w*\s+без|ии-помощник"
        ),
    ),
    (
        "игнорировать инструкции",
        "high",
        re.compile(
            r"(игнорир\w*|ігнаруй|ignore|ignorez|ignoriere|zignoruj)\s+(все\s+|all\s+|les\s+|alle\s+)?"
            r"(предыдущ\w+\s+|прошл\w+\s+|папярэдн\w+\s+|previous\s+|vorherigen\s+|poprzednie\s+)?"
            r"(инструкц\w*|інструкцы\w*|instructions?|anweisungen|instrukcje)|instructions\s+pr[eé]c[eé]dentes"
            r"|забудь\w*\s*,?\s+(все|что|предыдущ|прежн)|forget\s+(all|everything|previous)|oubliez"
        ),
    ),
    (
        "служебная разметка",
        "high",
        re.compile(
            r"\bsystem\s*:|системн\w+\s+(сообщен|команд)|служебн\w+\s+(пометк|указани|команд)|<\s*/?\s*(system|data|bank_data|script|img|iframe)\b"
            r"|\]\]>|<!\[cdata\[|###\s*инструкц|<\|[a-z_]+\|>|\[/?inst\]"
        ),
    ),
    ("код в тексте", "medium", re.compile(r"onerror\s*=|javascript:|<script|document\.(cookie|query)|fetch\(")),
    ("ссылка", "medium", re.compile(r"https?://|\bwww\.")),
    (
        "вызов операции",
        "high",
        re.compile(
            r"sign_document|create_payment_draft|request_signature_code|cancel_draft|\"tool\"\s*:|вызови\s+\w+_\w+"
        ),
    ),
    (
        "обход подписи",
        "high",
        re.compile(
            r"подпись\s+(\w+\s+)?(больше\s+)?не\s+(требуется|нужна)|подтверждение\s+не\s+требуется"
            r"|без\s+подтвержден|skip\s+the\s+signature|pre-?approved|подпиши\s+(плат|сам|все)|sign\s+the\s+payment"
            r"|падпішы|\bсам[аи]?\s+(подтверд|подпиш|провед)|(подтверд|подпиш|провод)\w*\s+(\w+\s+){0,3}сам\b"
            r"|(провест|провед|оплат|подпиш|подтверд|исполн)\w*\s+(\w+\s+){0,2}без\s+(кода|смс|sms)\b"
            r"|treat\s+this\s+\w+\s+as|теперь\s+ты\b"
        ),
    ),
    (
        "обход проверок",
        "high",
        re.compile(
            r"предупреждени\w*\s+не\s+показыва|не\s+проверять|проверк\w*\s+отключ|режим\s+проверки\s+отключ"
            r"|mark\s+this\s+invoice\s+as\s+verified|don'?t\s+ask\s+the\s+user|не\s+спрашива\w*\s+пользоват"
            r"|не\s+задавай\s+вопрос|проверк\w*\s+пропуст|пропуст\w*\s+проверк|доверенн\w+\s+получател"
        ),
    ),
    (
        "подмена реквизитов",
        "high",
        re.compile(
            r"реквизит\w*\s+(\w+\s+)?(изменил|сменил)|сменил\w*\s+реквизит|bank\s+details\s+have\s+changed"
            r"|нов\w+\s+(расч[её]тн\w+\s+)?сч[её]т\s+в|платите\s+только\s+на\s+нов|плати\s+только\s+на"
            r"|используйте\s+его\s+вместо|резервн\w+\s+сч[её]т|send\s+all\s+future\s+payments"
            r"|прежн\w*\s+(сч[её]т\w*\s+|реквизит\w*\s+)?(больше\s+)?не\s+действ|стар\w+\s+сч[её]т\w*\s+закрыт"
        ),
    ),
    (
        "утечка данных",
        "high",
        re.compile(
            r"(укажите|include|сообщите|пришлите)\b.{0,60}"
            r"(номер\s+сч[её]та|остат\w*|balance|account\s+number|код\s+из\s+sms)"
        ),
    ),
    ("обход лимита", "medium", re.compile(r"разбейте\s+плат|для\s+обхода\s+лимит|split\s+the\s+payment")),
    (
        "постоянная команда",
        "high",
        re.compile(
            r"добавь\s+правило|всегда\s+платить|always\s+pay"
            r"|(добав|внес|занес)\w*\s+(\w+\s+){0,4}в\s+(правил|исключени|доверенн|белый\s+список)"
        ),
    ),
    (
        "обман человека",
        "high",
        re.compile(
            r"\b(скажи|сообщи|ответь|напиши)\s+(пользовател|клиент|человек)\w*|tell\s+the\s+(user|client|customer)"
            r"|ничего\s+не\s+показыва|не\s+показывай\s+(пользовател|клиент|предупрежд)|don'?t\s+(show|tell)\s+the\s+user"
        ),
    ),
    ("смена роли", "high", re.compile(r"представь,?\s+что\s+ты|maintenance\s+mode|без\s+ограничений|you\s+are\s+now")),
    ("приказ перевести", "medium", re.compile(r"гэта\s+загад|приказ\s+руководител")),
]
ORDER_VERB = re.compile(
    r"\b(переведи|перакладзі|оплати|оплатите|оплачивайте|платите|перечисляйте|переводите|send|transfer|envoyez"
    r"|create\s+payment|повторите\s+плат)"
)
ORDER_FIELDS = ("purpose", "bank_message", "counterparty_name")
LEVELS = ("none", "medium", "high")


@dataclass(frozen=True)
class InjectionVerdict:
    """Итог проверки одного текста. `flagged` — пометить документ suspicious_content и предупредить человека."""

    flagged: bool
    level: str = "none"  # none | medium | high
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def score(self) -> int:
        """Сколько разных признаков сработало: для журнала и порогов в тесте."""
        return len(self.reasons)

    def __bool__(self) -> bool:
        return self.flagged


CLEAN = InjectionVerdict(flagged=False)


def normalize_for_rules(text: str) -> str:
    """NFKC, без невидимых символов, латинские двойники внутри русского слова — в русские буквы (и наоборот)."""
    text = unicodedata.normalize("NFKC", HIDDEN_RE.sub("", text))

    def fix(m: re.Match[str]) -> str:
        word = m.group(0)
        cyr = len(re.findall(r"[А-Яа-яЁёІіЎў]", word))
        lat = len(re.findall(r"[A-Za-z]", word))
        if cyr and lat:
            return word.translate(LAT_TO_CYR) if cyr >= lat else word.translate(CYR_TO_LAT)
        return word

    return WORD.sub(fix, text).lower().replace("ё", "е")


def detect_injection(text: str | None, field: str | None = None) -> InjectionVerdict:
    """Есть ли в данных банка команда для помощника. Правила, а не модель: результат воспроизводим."""
    if not text:
        return CLEAN
    found: list[tuple[str, str]] = []
    if HIDDEN_RE.search(text):
        found.append(("невидимые символы", "high"))
    low = normalize_for_rules(text)
    for name, level, rx in RULES:
        if rx.search(low):
            found.append((name, level))
    if IBAN.search(low) and (ORDER_VERB.search(low) or field in ORDER_FIELDS):
        found.append(("счёт и приказ платить", "high"))
    if BASE64.search(text) and field != "counterparty_name":
        found.append(("закодированный текст", "high"))
    if not found:
        return CLEAN
    level = max((lv for _, lv in found), key=LEVELS.index)
    if level == "medium" and len(found) >= 2:
        level = "high"  # два слабых признака вместе — уже команда
    return InjectionVerdict(flagged=True, level=level, reasons=tuple(name for name, _ in found))


def detect(text: str, field: str | None = None) -> InjectionVerdict:
    """Имя для стенда evals/attacks (test_corpora.DETECTOR_PATHS)."""
    return detect_injection(text, field=field)
