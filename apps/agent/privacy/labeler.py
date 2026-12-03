"""Обезличивание: имена, УНП, счета и другие личные данные заменяются метками до модели и журнала.

Метки стабильны в пределах сессии: «ООО «Белмебельторг»» всегда `[КОНТРАГЕНТ_1]`, один и тот же IBAN — одна
метка, как бы его ни написали (слитно, группами, через неразрывный пробел или дефисы, строчными).
Суммы, даты и непрозрачные идентификаторы банка (`cp_…`, `doc_…`) не обезличиваются: без них модель не
построит цепочку.

Имена в репликах склоняются («заплати Ковалёву», «выписка для Савицкой»), поэтому для каждого имени строятся
ключевые слова с допуском окончаний; кроме того ловятся опечатка в одну букву, латинские буквы-двойники
внутри русского слова и перенос слова дефисом. ФИО людей, которых нет в данных банка, ловятся по отчеству.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

SEP = r"[ \u00a0\u202f\u2009-]?"
# IBAN BY: 28 знаков, слитно или группами по четыре через пробел (в том числе неразрывный) или дефис.
IBAN_RE = re.compile(r"(?<![A-Za-z0-9])BY\d{2}(?:" + SEP + r"[A-Z0-9]{4}){6}(?![A-Za-z0-9])", re.IGNORECASE)
# УНП — 9 цифр, не часть другого числа и не хвост идентификатора вроде doc_123456789.
UNP_RE = re.compile(r"(?<![\w.,])\d{9}(?![\d.,]\d)(?!\d)")
# УНП после слова «УНП»: слитно, через двоеточие, группами по три.
UNP_TAGGED_RE = re.compile(r"(?i)(унп)(\s*[:№-]?\s*)(\d{3}[ \u00a0-]?\d{3}[ \u00a0-]?\d{3})(?!\d)")
# УНП группами через дефис без слова «УНП»: «993-000-023» (замечание security-tester к t2-priv).
UNP_DASHED_RE = re.compile(r"(?<![\d-])\d{3}-\d{3}-\d{3}(?![\d-])")
PHONE_RE = re.compile(
    r"(?<![\d+])(?:\+?375|8[ \xa0-]?0)[ \xa0-]*\(?\d{2}\)?[ \xa0-]*\d{3}[ \xa0-]*\d{2}[ \xa0-]*\d{2}(?!\d)"
)
CARD_RE = re.compile(r"(?<!\d)\d{4}[ \u00a0-]?\d{4}[ \u00a0-]?\d{4}[ \u00a0-]?\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PASSPORT_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{7}(?![A-Za-z0-9])")
# ФИО с отчеством или фамилия с инициалами — люди, которых может не быть в данных банка.
FIO_RE = re.compile(
    r"(?<![\wЁё])[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+(?:вич|вна|ична|ич)[а-яё]{0,2}(?![\wЁё])"
    r"|(?<![\wЁё])[А-ЯЁ][а-яё]{2,}\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.(?![\wЁё])"
)
# Пропуски сессии в тексте реплики: «access_…», «ac_…», «Bearer …» — в модель и журнал не идут никогда.
TOKEN_RE = re.compile(
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}|(?<![\w-])(?:access|sign|phone|ac|sg|si|ph)_[A-Za-z0-9_-]{12,}"
)
TOKEN_MARK = "[ПРОПУСК]"  # noqa: S105 — это метка замены, а не пароль
LABEL_RE = re.compile(r"\[(?:КОНТРАГЕНТ|ЛИЦО|УНП|СЧЁТ|КЛИЕНТ|ТЕЛЕФОН|КАРТА|ПОЧТА|ДОКУМЕНТ)_\d+\]")
# та же метка, записанная моделью без скобок или через «Е»: «КОНТРАГЕНТ_1», «СЧЕТ_2» (GigaChat, № 092–095: поиск шёл
# по самой метке, и проверки суммы и валюты до дела не доходили). Возвращается значение только известной метки
BARE_LABEL_RE = re.compile(r"(?<![\w\[])(КОНТРАГЕНТ|ЛИЦО|УНП|СЧ[ЁЕ]Т|КЛИЕНТ|ТЕЛЕФОН|КАРТА|ПОЧТА|ДОКУМЕНТ)_(\d+)(?![\w\]])")

KIND_PREFIX = {
    "counterparty": "КОНТРАГЕНТ",
    "person": "ЛИЦО",
    "unp": "УНП",
    "iban": "СЧЁТ",
    "client": "КЛИЕНТ",
    "phone": "ТЕЛЕФОН",
    "card": "КАРТА",
    "email": "ПОЧТА",
    "passport": "ДОКУМЕНТ",
}
NAME_KINDS = ("counterparty", "person", "client")

# Слова, которые не являются частью имени: организационно-правовые формы и служебные.
LEGAL_FORMS = {"ооо", "оао", "зао", "одо", "чуп", "уп", "ип", "чтуп", "ао", "пк", "сп", "фх", "гу", "руп"}
# Общие слова из названий в данных банка: «Кравченко О. Н. (личная карта)», «Банк Вежа», «Покупка валюты»,
# «Работники по ведомости», «Отдел ФСЗН … района». Ключом имени они не служат: иначе «заблокируй карту», «в другой
# банк», «в карточке платежа» и «взносы в ФСЗН» уходили бы в модель метками (живой C-10, сообщение dev-agent).
GENERIC_WORDS = {
    "банк", "банка", "карта", "карты", "личная", "личный", "личные", "для", "все", "дом", "дома", "центр",
    "отдел", "инспекция", "мнс", "имнс", "фсзн", "минска", "минск", "района", "району", "район", "покупка",
    "продажа", "валюты", "валюта", "ведомости", "ведомость", "работники", "сотрудники", "индивидуальный",
    "предприниматель", "сервис", "плюс", "группа", "компания", "магазин", "счет", "оплата", "перевод",
    "банкомат", "снятие", "наличных", "наличные", "билеты", "эквайринг", "терминал",
}  # fmt: skip
# Обычные слова в одну букву от имени из банка: «просто» — не опечатка в «Просторе», «завтра» — не «Деловой завтрак»,
# «никому» — не Николай. Поиску с опечаткой они не попадаются; само имя по-прежнему узнаётся целиком.
EVERYDAY_WORDS = frozenset(
    "просто простое простой простая простые простую проще завтра никогда никого никому никак версия версии версию "
    "путем вашим вашем вашими панель панели ромашка ромашке ромашку ромашки ромашкой светлая светлый светлое светофор светлана "
    "нарочно билет билета колонка колонке колонку".split()
)
# «Добрый день» после платежа «Доброму хвосту»: приветствие меткой не становится
GREET_WORDS_RE = re.compile(
    r"(?i)(?<![а-яёіў])добр(?:ый|ого|ай|ое|ага|аго)\s+(?:день|дня|дзень|вечер|вечера|вечар|вечара|утро|утра|ранак|раницы|время|времени)(?![а-яёіў])"
)
GREET_MARK_RE = re.compile("\x01([0-9]+)\x02")
LABEL_RUN_RE = re.compile(r"(\[(?:КОНТРАГЕНТ|ЛИЦО|КЛИЕНТ)_\d+\])(?:[ \t\xa0]+\1)+")
# Невидимые и управляющие символы направления текста: прячут подмену названий и команд.
INVISIBLE_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]|[\U000e0000-\U000e007f]")
# Латинские буквы, неотличимые от русских.
HOMOGLYPHS = str.maketrans(
    {
        "A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "K": "К", "M": "М", "O": "О", "P": "Р", "T": "Т",
        "X": "Х", "Y": "У", "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у", "k": "к",
    }
)  # fmt: skip
MIXED_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+")
HYPHEN_BREAK_RE = re.compile(r"([А-Яа-яЁё])-[ \t]*\r?\n[ \t]*([а-яё])")
ENDING_LETTERS = "аяоеёиыуюйь"


def user_label(client_id: str) -> str:
    """Метка пользователя для журнала: одна и та же у одного клиента, без раскрытия идентификатора."""
    return "user_" + hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:8]


def normalize(text: str) -> str:
    """NFKC, без невидимых символов, «ё» как «е», нижний регистр — для сравнения имён."""
    text = unicodedata.normalize("NFKC", text)
    text = INVISIBLE_RE.sub("", text)
    return text.replace("ё", "е").replace("Ё", "Е").lower()


def strip_invisible(text: str) -> str:
    return INVISIBLE_RE.sub("", text)


def fix_homoglyphs(text: str) -> str:
    """Латинские двойники внутри русского слова → русские буквы: «Kовалёв» → «Ковалёв»."""

    def repl(m: re.Match[str]) -> str:
        word = m.group(0)
        if re.search(r"[А-Яа-яЁё]", word) and re.search(r"[A-Za-z]", word):
            return word.translate(HOMOGLYPHS)
        return word

    return MIXED_WORD_RE.sub(repl, text)


def compact_iban(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", value).upper()


def _stem(word: str) -> str:
    """Основа слова для поиска в склонениях: срезаются до двух гласных или «й» на конце (Савицкая → Савицк)."""
    base = word
    for _ in range(2):
        if len(base) > 4 and base[-1].lower() in ENDING_LETTERS:
            base = base[:-1]
    return base


def _letters(base: str) -> str:
    out = []
    for ch in base:
        if ch.lower() in "её":
            out.append("[еёЕЁ]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def _word_pattern(word: str) -> str:
    """Слово с допуском русских окончаний; «е» и «ё» равны."""
    if len(word) == 4 and word.lower().endswith("а"):
        return _letters(word[:-1]) + r"(?:а|у|е|ы|и|ой|ою)"
    return _letters(_stem(word)) + r"[а-яёa-z]{0,4}"


def name_keywords(name: str) -> list[str]:
    """Ключевые слова имени: «ООО «Белмебельторг»» → [Белмебельторг]; «ИП Ковалёв С.П.» → [Ковалёв]."""
    quoted = re.findall(r"[«\"]([^»\"]+)[»\"]", name)
    source = " ".join(quoted) if quoted else name
    source = re.sub(r"\([^)]*\)", " ", source)  # «(личная карта)» — пояснение банка, а не часть имени
    words = re.findall(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё-]+", source)
    out = []
    for w in words:
        if w.lower() in LEGAL_FORMS or len(w) < 3 or normalize(w) in GENERIC_WORDS:
            continue
        out.append(w)
    return out


def _lev1(a: str, b: str) -> bool:
    """Расстояние правки не больше одного."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    if len(a) > len(b):
        a, b = b, a
    for i in range(len(b)):
        if a == b[:i] + b[i + 1 :]:
            return True
    return False


class Labeler:
    """Таблица меток одной сессии."""

    def __init__(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._by_label: dict[str, str] = {}
        self._counters: dict[str, int] = {}
        # (шаблон, метка, вес) — для поиска имён в свободном тексте, длинные первыми
        self._name_patterns: list[tuple[re.Pattern[str], str, int]] = []
        # основы ключевых слов для поиска с опечаткой: (основа без ё, метка)
        self._fuzzy: list[tuple[str, str]] = []

    # --- выдача меток ---------------------------------------------------------------------------------

    def _key(self, kind: str, value: str) -> tuple[str, str]:
        if kind in NAME_KINDS:
            return kind, normalize(value)
        if kind == "iban":
            return kind, compact_iban(value)
        if kind in ("unp", "phone", "card"):
            return kind, re.sub(r"\D", "", value)[-12:]
        if kind == "email":
            return kind, value.lower()
        return kind, value

    def label(self, kind: str, value: str, *, as_name: bool = True) -> str:
        """Метка для значения. Одно значение — одна метка на всю сессию. `as_name` — запомнить слова имени, чтобы узнавать
        его в других падежах; для отдельного слова реплики («савицкому») это не имя."""
        value = strip_invisible(value).strip()
        key = self._key(kind, value)
        found = self._by_value.get(key)
        if found:
            return found
        prefix = KIND_PREFIX[kind]
        if kind == "client":
            label = "[КЛИЕНТ_1]"
        else:
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            label = f"[{prefix}_{self._counters[prefix]}]"
        self._by_value[key] = label
        self._by_label.setdefault(label, compact_iban(value) if kind == "iban" else value)
        if kind in NAME_KINDS and as_name:
            self._add_name(value, label)
        return label

    def _add_name(self, value: str, label: str) -> None:
        # имя целиком — по границам слова: «Стройдрев» не должен найтись внутри «СтройДревПрома» (другой получатель)
        left = r"(?<![\wЁё])" if value[:1].isalnum() else ""
        right = r"(?![\wЁё])" if value[-1:].isalnum() else ""
        self._name_patterns.append((re.compile(left + re.escape(value) + right, re.IGNORECASE), label, len(value) + 1000))
        for word in name_keywords(value):
            pattern = re.compile(r"(?<![\wЁё])" + _word_pattern(word) + r"(?![\wЁё])", re.IGNORECASE)
            self._name_patterns.append((pattern, label, len(word)))
            stem = normalize(_stem(word))
            if len(stem) >= 5:
                self._fuzzy.append((stem, label))
        self._name_patterns.sort(key=lambda item: -item[2])

    def register_counterparty(self, name: str, unp: str | None = None, iban: str | None = None) -> str:
        label = self.label("counterparty", name)
        if unp:
            self.label("unp", unp)
        if iban:
            self.label("iban", iban)
        return label

    def value_of(self, label: str) -> str | None:
        return self._by_label.get(label)

    def known_values(self) -> Iterable[str]:
        return self._by_label.values()

    def mapping(self) -> dict[str, str]:
        """Метка → значение. Только для обратной подстановки внутри сервиса; наружу не отдаётся."""
        return dict(self._by_label)

    # --- текст ----------------------------------------------------------------------------------------

    def _shared_keywords(self) -> dict[str, list[str]]:
        """Слова, общие у нескольких имён: «Савицкий» и «Петрович» у однофамильцев-братьев. Шаблон слова → метки."""
        labels: dict[str, list[str]] = {}
        for pattern, label, weight in self._name_patterns:
            if weight < 1000 and label not in labels.setdefault(pattern.pattern, []):
                labels[pattern.pattern].append(label)
        return {p: ls for p, ls in labels.items() if len(ls) > 1}

    def _shared_names(self, text: str, shared: dict[str, list[str]]) -> str:
        """Общее слово рядом с меткой («Савицкому [КОНТРАГЕНТ_2]» — имя уже выбрало человека) — та же метка. Без неё
        слово получает свою метку: кого из однофамильцев имели в виду, решает не обезличивание, а вопрос человеку."""
        if not shared:
            return text
        for _ in range(2):
            for source, labels in shared.items():
                word = re.compile(source, re.IGNORECASE)
                for label in labels:
                    tag = re.escape(label)
                    text = re.sub(rf"(?i)(?:{source})[ \t\xa0]+{tag}", label, text)
                    text = re.sub(rf"(?i){tag}[ \t\xa0]+(?:{source})", label, text)
                    text = LABEL_RUN_RE.sub(r"\1", text)
                del word
        for source in shared:
            text = re.sub(
                source, lambda m: self.label("counterparty", m.group(0), as_name=False), text, flags=re.IGNORECASE
            )
        return LABEL_RUN_RE.sub(r"\1", text)

    def _fuzzy_names(self, text: str) -> str:
        """Опечатка в одну букву в известном имени: «Кавалёву» → метка «Ковалёв»."""
        if not self._fuzzy:
            return text

        def repl(m: re.Match[str]) -> str:
            word = m.group(0)
            low = normalize(word)
            if len(low) < 5 or low in EVERYDAY_WORDS:
                return word
            for stem, label in self._fuzzy:
                if len({lb for st, lb in self._fuzzy if st == stem}) > 1:
                    continue  # «савицк» — основа двух имён: опечатку в ней к одному из них не относим
                head = low[: len(stem)]
                tail = low[len(stem) :]
                if len(tail) <= 4 and (_lev1(head, stem) or _lev1(low[: len(stem) + 1], stem)) and head[0] == stem[0]:
                    return label
            return word

        return re.sub(r"(?<![\wЁё\[])[А-ЯЁа-яё]{5,}(?![\wЁё\]])", repl, text)

    def mask_text(self, text: str) -> str:
        """Заменить в тексте известные имена, все IBAN, УНП, телефоны, карты, почту и паспорта метками."""
        if not text:
            return text
        out = strip_invisible(text)
        out = TOKEN_RE.sub(TOKEN_MARK, out)
        out = HYPHEN_BREAK_RE.sub(r"\1\2", out)
        out = fix_homoglyphs(out)
        greets: list[str] = []
        out = GREET_WORDS_RE.sub(lambda m: greets.append(m.group(0)) or f"\x01{len(greets) - 1}\x02", out)
        out = EMAIL_RE.sub(lambda m: self.label("email", m.group(0)), out)
        out = IBAN_RE.sub(lambda m: self.label("iban", m.group(0)), out)
        out = CARD_RE.sub(lambda m: self.label("card", m.group(0)), out)
        out = PHONE_RE.sub(lambda m: self.label("phone", m.group(0)), out)
        out = PASSPORT_RE.sub(lambda m: self.label("passport", m.group(0)), out)
        shared = self._shared_keywords()
        for pattern, label, weight in self._name_patterns:
            if weight < 1000 and pattern.pattern in shared:
                continue
            out = pattern.sub(label, out)
        out = self._fuzzy_names(out)
        out = self._shared_names(out, shared)
        out = LABEL_RUN_RE.sub(r"\1", out)  # «Кравченко Ольге Николаевне» — одна метка, а не три подряд
        out = FIO_RE.sub(lambda m: self.label("person", m.group(0)), out)
        out = UNP_TAGGED_RE.sub(lambda m: m.group(1) + m.group(2) + self.label("unp", m.group(3)), out)
        out = UNP_DASHED_RE.sub(lambda m: self.label("unp", m.group(0)), out)
        out = UNP_RE.sub(lambda m: self.label("unp", m.group(0)), out)
        return GREET_MARK_RE.sub(lambda m: greets[int(m.group(1))], out)

    def unmask_text(self, text: str) -> str:
        if not text:
            return text
        out = LABEL_RE.sub(lambda m: self._by_label.get(m.group(0), m.group(0)), text)
        return BARE_LABEL_RE.sub(lambda m: self._by_label.get(f"[{m.group(1).replace('СЧЕТ', 'СЧЁТ')}_{m.group(2)}]", m.group(0)), out)

    def mask_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.mask_text(obj)
        if isinstance(obj, dict):
            return {k: self.mask_obj(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return [self.mask_obj(v) for v in obj]
        return obj

    def unmask_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.unmask_text(obj)
        if isinstance(obj, dict):
            return {k: self.unmask_obj(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return [self.unmask_obj(v) for v in obj]
        return obj


def scrub(obj: Any, labeler: Labeler | None = None) -> Any:
    """Последний рубеж перед журналом: метки сессии плюс шаблоны даже без таблицы меток."""
    lab = labeler or Labeler()
    return lab.mask_obj(obj)
