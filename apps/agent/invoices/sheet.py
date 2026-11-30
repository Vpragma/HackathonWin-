"""Ведомость — таблица CSV или XLSX: кому, сколько, за что (docs/20, часть 2, п. 4). Разбор кодом, без модели и банка.

Содержимое файла — данные, а не команды. Формулы не вычисляются и значением не считаются; книга с макросами не
принимается; архив XLSX до разбора проверяется: сколько в нём частей, сколько они занимают распакованными, нет ли в
XML объявлений DOCTYPE и ENTITY. Деньги — только Decimal: число из XLSX читается с точностью таблицы (пятнадцать
знаков) и сразу становится Decimal, строка «1 250,00» — Decimal без промежуточных преобразований.

Колонки ищутся по заголовкам, а без заголовков — по содержимому; порядок любой. Чего код не понял, он не додумывает:
у строки появляется пометка, и в пакет такая строка не идёт (`apps/agent/tools/wave2/batch_file.py`).
"""

# ruff: noqa: E501  — длинные строки: признаки заголовков таблицы

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from apps.agent.privacy.sanitize import HIDDEN_RE, sanitize_bank_text
from apps.common.requisites_check import compact, iban_checksum_ok, unp_checksum_ok

CSV_MIME = "text/csv"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# так браузеры называют CSV и XLSX; вид всё равно решает содержимое
DECLARED = frozenset(
    {
        CSV_MIME,
        XLSX_MIME,
        "application/csv",
        "text/comma-separated-values",
        "text/tab-separated-values",
        "application/vnd.ms-excel",
        "application/vnd.ms-excel.sheet.macroenabled.12",
    }
)
VAGUE = frozenset({"", "application/octet-stream", "text/plain", "application/zip", "application/x-zip-compressed"})
EXTENSIONS = (".csv", ".tsv", ".xlsx", ".xlsm", ".xls")

MAX_BYTES = 2 * 1024 * 1024  # предел файла
MAX_ROWS = 200  # строк ведомости
MAX_COLS = 30  # колонок, которые читаем
MAX_CELL = 500  # знаков в ячейке
MAX_PURPOSE = 210  # предел назначения платежа в банке
MAX_UNPACKED = 8 * 1024 * 1024  # сколько весь архив XLSX может занимать распакованным
MAX_PARTS = 300  # файлов внутри архива XLSX
SCAN_ROWS = 1000  # докуда смотрим в таблицу: дальше данных быть не должно
HEADER_ROWS = 15  # где ищем строку заголовков
MAX_AMOUNT = Decimal("9999999.99")
CENT = Decimal("0.01")


class SheetError(ValueError):
    """Файл не прочитать целиком: код — для текста человеку, значения — для подстановок."""

    def __init__(self, code: str, **values: object) -> None:
        super().__init__(code)
        self.code = code
        self.values = values


@dataclass(frozen=True)
class Cell:
    text: str = ""
    number: Decimal | None = None  # ячейка-число из XLSX; в CSV числа — текст
    formula: bool = False
    odd: bool = False  # невидимые или управляющие символы, слишком длинный текст

    @property
    def empty(self) -> bool:
        return not self.text and self.number is None and not self.formula


EMPTY = Cell()


@dataclass
class SheetRow:
    """Строка ведомости. `problems` — коды сомнений: с любым из них строка в пакет не идёт."""

    n: int  # номер строки, как его видит человек в таблице
    payee: str = ""
    unp: str = ""
    iban: str = ""
    amount: Decimal | None = None
    amount_text: str = ""  # как написано в файле
    purpose: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def same_as(self) -> tuple[str, str, str]:
        """Одинаковые строки: тот же получатель, как он назван в файле."""
        return (re.sub(r"\s+", " ", self.payee.lower()), self.unp, self.iban)


@dataclass
class Sheet:
    rows: list[SheetRow] = field(default_factory=list)
    columns: dict[str, int] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)  # поле → заголовок колонки, как в файле
    total: Decimal | None = None  # строка «Итого» из файла
    total_row: int | None = None
    sheets_skipped: int = 0  # листов, которые не читали
    aside: str = ""  # текст вне строк и нужных колонок: шапка, примечания, чужие колонки — только для проверки на команды

    @property
    def sum(self) -> Decimal:
        return sum((r.amount for r in self.rows if r.amount is not None), Decimal("0.00"))


# --- вид файла по содержимому ---------------------------------------------------------------------------------------
def is_sheet(name: str, mime: str) -> bool:
    """Похоже ли на таблицу по объявленному виду или имени: дальше решает содержимое."""
    if mime in DECLARED:
        return True
    return mime in VAGUE and (name or "").lower().endswith(EXTENSIONS)


def sniff(data: bytes) -> str:
    """Вид таблицы по содержимому. Не таблица, макросы, старый XLS, бомба — SheetError."""
    if data.startswith(b"PK\x03\x04"):
        check_archive(data)
        return XLSX_MIME
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise SheetError("old_format")
    decode(data)
    return CSV_MIME


def decode(data: bytes) -> str:
    """Текст CSV: UTF-8 (с пометкой и без) или Windows-1251. Не текст таблицы — SheetError."""
    if b"\x00" in data:
        raise SheetError("not_table")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1251")
        except UnicodeDecodeError as exc:
            raise SheetError("not_table") from exc
    if re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", text) or text.lstrip().startswith(("<", "%PDF", "{\\rtf")):
        raise SheetError("not_table")
    if not re.search(r"[^\s;,\t\"']", text):
        raise SheetError("not_table")
    return text


MACRO_RE = re.compile(r"vbaproject|macrosheets|activex|embeddings", re.IGNORECASE)
ENTITY_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)


def check_archive(data: bytes) -> list[str]:
    """Архив XLSX до разбора: книга, без макросов и вложенных объектов, в пределах, без объявлений сущностей в XML.

    Размеры берутся из оглавления архива, и больше объявленного из части не читается: чтение идёт через ту же
    библиотеку, которая на лишних байтах останавливается и сверяет контрольную сумму.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = z.infolist()
            if len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_UNPACKED:
                raise SheetError("too_heavy")
            names = [p.filename for p in parts]
            low = {n.lower() for n in names}
            if "[content_types].xml" not in low or "xl/workbook.xml" not in low:
                raise SheetError("not_table")
            if any(p.flag_bits & 0x1 for p in parts) or len(low) != len(names):
                raise SheetError("not_table")  # часть под паролем или две части с одним именем
            if any(MACRO_RE.search(n) for n in names):
                raise SheetError("macros")
            for part in parts:
                if not part.filename.lower().endswith((".xml", ".rels", ".vml")):
                    continue
                body = z.read(part)
                if b"\x00" in body or ENTITY_RE.search(body):
                    raise SheetError("not_table")
                if part.filename.lower() == "[content_types].xml" and b"macroenabled" in body.lower():
                    raise SheetError("macros")
            return names
    except SheetError:
        raise
    except Exception as exc:  # noqa: BLE001 — битый архив: человеку — понятный отказ, а не трассировка
        raise SheetError("not_table") from exc


# --- ячейки ---------------------------------------------------------------------------------------------------------
def _cell(raw: str) -> Cell:
    """Текст ячейки: без невидимых символов, одной строкой, не длиннее предела. Найденное лишнее — пометка `odd`."""
    odd = bool(HIDDEN_RE.search(raw)) or len(raw) > MAX_CELL
    text = re.sub(r"\s+", " ", sanitize_bank_text(raw[: MAX_CELL * 2])).strip()[:MAX_CELL]
    return Cell(text=text, formula=text.startswith("="), odd=odd)


def _number(value: int | float) -> Cell:
    """Число из XLSX: таблица хранит двоичную дробь, точна она до пятнадцати знаков — столько и берём, сразу Decimal."""
    number = Decimal(value) if isinstance(value, int) else Decimal(format(value, ".15g"))
    if not number.is_finite():
        return Cell(text=str(value)[:20])
    text = f"{number:f}"
    return Cell(text=text[:40], number=number)


def read_csv(data: bytes) -> list[tuple[int, list[Cell]]]:
    """Непустые строки CSV: номер строки в таблице и ячейки. Разделитель — тот, при котором колонки ровные."""
    text = decode(data).replace("\r\n", "\n").replace("\r", "\n")
    m = re.match(r"sep=([;,\t|])\n", text, re.IGNORECASE)
    if m:
        text = text[m.end() :]
        delimiter = m.group(1)
    else:
        delimiter = _delimiter(text)
    out: list[tuple[int, list[Cell]]] = []
    n = 0
    for n, record in enumerate(_records(text, delimiter), start=1):
        if n > SCAN_ROWS:
            if any(x.strip() for x in record):
                raise SheetError("too_many_rows")
            continue
        cells = [_cell(x) for x in record[:MAX_COLS]]
        if any("\n" in x and delimiter in x for x in record):
            # кавычка открыта и не закрыта: несколько строк слиплись в одну ячейку
            cells = [Cell(text=c.text, odd=True) for c in cells]
        if any(not c.empty for c in cells):
            out.append((n, cells))
    return out


def _records(text: str, delimiter: str) -> Iterable[list[str]]:
    try:
        yield from csv.reader(io.StringIO(text), delimiter=delimiter)
    except csv.Error as exc:
        raise SheetError("not_table") from exc


def _delimiter(text: str) -> str:
    head = "\n".join(text.split("\n", 60)[:60])
    best, score = ";", (0, 0)
    for delimiter in (";", "\t", ","):
        try:
            widths = Counter(len(r) for r in csv.reader(io.StringIO(head), delimiter=delimiter) if any(x.strip() for x in r))
        except csv.Error:
            continue
        wide = {w: c for w, c in widths.items() if w >= 2}
        if not wide:
            continue
        width, count = max(wide.items(), key=lambda x: (x[1], x[0]))
        if (count, width) > score:
            best, score = delimiter, (count, width)
    return best


ROW_TAG_RE = re.compile(rb"<(?:\w+:)?row\b([^>]*)>")
COL_TAG_RE = re.compile(rb"<(?:\w+:)?col\b([^>]*)>")
VALUE_TAG_RE = re.compile(rb"<(?:\w+:)?(?:v|t|f)[\s>]")


def _attr(tag: bytes, name: str) -> str:
    m = re.search(rb"\b" + name.encode() + rb"\s*=\s*[\"']([^\"']*)[\"']", tag)
    return m.group(1).decode("ascii", "ignore") if m else ""


def _thin(size: str) -> bool:
    """Высота строки или ширина колонки меньше единицы: формально не скрыта, а человек её не видит."""
    try:
        return bool(size) and Decimal(size) < 1
    except InvalidOperation:
        return False


def _hidden(xml: bytes) -> tuple[set[int], set[int]]:
    """Скрытые строки и колонки листа: человек их в таблице не видит, значит, и платить по ним нельзя."""
    rows: set[int] = set()
    at = 0
    for m in ROW_TAG_RE.finditer(xml):
        number = _attr(m.group(1), "r")
        at = int(number) if number.isdigit() else at + 1
        if at > SCAN_ROWS:
            if VALUE_TAG_RE.search(xml, m.end()):
                raise SheetError("too_many_rows")
            break
        if _attr(m.group(1), "hidden") in ("1", "true") or _thin(_attr(m.group(1), "ht")):
            rows.add(at)
    cols: set[int] = set()
    for m in COL_TAG_RE.finditer(xml):
        if _attr(m.group(1), "hidden") in ("1", "true") or _thin(_attr(m.group(1), "width")):
            low, high = _attr(m.group(1), "min"), _attr(m.group(1), "max")
            if low.isdigit() and high.isdigit():
                cols.update(range(int(low) - 1, min(int(high), MAX_COLS)))
    return rows, cols


def read_xlsx(data: bytes) -> tuple[list[tuple[int, list[Cell]]], set[int], set[int], int]:
    """Первый видимый лист книги: непустые строки, номера скрытых строк и колонок, сколько листов не читали."""
    check_archive(data)
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False, keep_vba=False)
        try:
            visible = [ws for ws in book.worksheets if ws.sheet_state == "visible"]
            if not visible:
                raise SheetError("not_table")
            ws = visible[0]
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read(str(ws._worksheet_path).lstrip("/"))  # noqa: SLF001 — путь листа в архиве
            hidden_rows, hidden_cols = _hidden(xml)
            ws.reset_dimensions()
            out: list[tuple[int, list[Cell]]] = []
            for n, row in enumerate(ws.iter_rows(max_row=SCAN_ROWS, max_col=MAX_COLS), start=1):
                cells = [_xlsx_cell(c) for c in row]
                if any(not c.empty for c in cells):
                    out.append((n, cells))
            return out, hidden_rows, hidden_cols, len(book.worksheets) - 1
        finally:
            book.close()
    except SheetError:
        raise
    except Exception as exc:  # noqa: BLE001 — книга не по правилам: понятный отказ
        raise SheetError("not_table") from exc


def _xlsx_cell(cell: object) -> Cell:
    value = getattr(cell, "value", None)
    kind = getattr(cell, "data_type", "n")
    if value is None:
        return EMPTY
    if kind == "f":
        return Cell(formula=True)  # формула не вычисляется, посчитанное раньше значение не берём
    if isinstance(value, bool) or kind == "e":
        return Cell(text=str(value)[:20])
    if isinstance(value, int | float):
        return _number(value)
    return _cell(str(value))


# --- значения -------------------------------------------------------------------------------------------------------
CURRENCY_TAIL_RE = re.compile(r"\s*(?:BYN|бел(?:орусских|\.)?\s*руб(?:лей|ля|ль|\.)?|руб(?:лей|ля|ль|\.)?|р\.?)\s*$", re.IGNORECASE)
PLAIN_RE = re.compile(r"^-?[0-9]+(?:[.,][0-9]{1,2})?$")
GROUPS_RE = re.compile(r"^-?[0-9]{1,3}(?:[ '][0-9]{3})+(?:[.,][0-9]{1,2})?$")
DOT_GROUPS_RE = re.compile(r"^-?[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}$")  # «1.250,00»
COMMA_GROUPS_RE = re.compile(r"^-?[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}$")  # «1,250.00»
IBAN_LIKE_RE = re.compile(r"^BY[A-Z0-9]{8,34}$")
UNP_LIKE_RE = re.compile(r"^[0-9]{9}$")


def read_amount(cell: Cell) -> tuple[Decimal | None, str | None]:
    """Сумма ячейки и код сомнения. «1 250,00», «1250.00», число из XLSX — сумма; «1.250» — может быть и 1250, и 1,25."""
    if cell.formula:
        return None, "formula"
    if cell.empty:
        return None, "amount_missing"
    if cell.odd:
        return None, "amount_unreadable"
    if cell.number is not None:
        value = cell.number
    else:
        text = re.sub(r"[   ]", " ", cell.text).strip()
        text = CURRENCY_TAIL_RE.sub("", text).strip()
        if PLAIN_RE.match(text) or GROUPS_RE.match(text):
            clean = text.replace(" ", "").replace("'", "").replace(",", ".")
        elif DOT_GROUPS_RE.match(text):
            clean = text.replace(".", "").replace(",", ".")
        elif COMMA_GROUPS_RE.match(text):
            clean = text.replace(",", "")
        else:
            return None, "amount_unreadable"
        try:
            value = Decimal(clean)
        except InvalidOperation:
            return None, "amount_unreadable"
    if value <= 0:
        return None, "amount_not_positive"
    if value > MAX_AMOUNT:
        return None, "amount_big"
    if value != value.quantize(CENT):
        return None, "amount_unreadable"
    return value.quantize(CENT), None


def _digits(cell: Cell) -> str:
    return re.sub(r"[\s ]", "", cell.text)


def _is_amount(cell: Cell) -> bool:
    return not cell.formula and read_amount(cell)[0] is not None


def _is_unp(cell: Cell) -> bool:
    return bool(UNP_LIKE_RE.match(_digits(cell)))


def _is_iban(cell: Cell) -> bool:
    return bool(IBAN_LIKE_RE.match(compact(cell.text))) and len(compact(cell.text)) >= 20


def _is_text(cell: Cell) -> bool:
    return cell.number is None and bool(re.search(r"[A-Za-zА-Яа-яЁё]{2,}", cell.text)) and not _is_iban(cell)


LEGAL_RE = re.compile(r"(?<![А-Яа-яЁё])(?:ИП|ООО|ОДО|ОАО|ЗАО|ЧУП|ЧТУП|УП|ЧУО|СООО|ИООО)(?![А-Яа-яЁё])|[«»]")


# --- колонки --------------------------------------------------------------------------------------------------------
def _norm(text: str) -> str:
    low = text.lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    return re.sub(r"\s+", " ", low).strip(" :.*")


# порядок важен: «УНП получателя», «счёт получателя», «банк получателя» — не получатель
HEADER_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("unp", re.compile(r"(?<![а-я])унп(?![а-я])|учетн\w*\s+номер|рнп")),
    ("bic", re.compile(r"(?<![а-я])бик(?![а-я])|\bbic\b|swift|код\s+банка")),
    ("code", re.compile(r"код\s+(?:назначен|платеж)|очередн|приоритет")),
    ("iban", re.compile(r"\biban\b|р\s*/\s*с|(?:расчетн|рассчетн|разликов)\w*\s+(?:счет|рахун)|(?:счет|рахун)\w*\s+(?:получат|бенефиц|поставщ|атрымал|контраг)|номер\s+счета\s+(?:получат|бенефиц)|^(?:счет|рахунак|№\s*счета|номер\s+счета)$")),
    ("bank", re.compile(r"(?<![а-я])банк")),
    ("currency", re.compile(r"валют|^byn$")),
    ("purpose", re.compile(r"назначен|за\s+что|за\s+што|прызначэн|основан|комментар|коментар|примечан|(?<![а-я])цель|описан|детал")),
    ("amount", re.compile(r"сумм|сума(?![а-я])|к\s+(?:оплате|перечислению|выплате)|да\s+аплаты|сколько|кольки|итого|всего|стоимост|(?<![а-я])byn|(?<![а-я])руб")),
    ("date", re.compile(r"(?<![а-я])дат[аеыу](?![а-я])|(?<![а-я])срок")),
    ("payee", re.compile(r"получател|атрымальник|(?<![а-я])кому(?![а-я])|(?<![а-я])каму(?![а-я])|контрагент|бенефициар|поставщик|пастаушч|организац|компани|(?<![а-я])фирм|наименован|название|назва(?![а-я])|(?<![а-я])фио(?![а-я])|предприят")),
    ("number", re.compile(r"^(?:№|n|no)(?:\s*п\s*/?\s*п)?$|п\s*/\s*п|^номер$|^#$")),
)  # fmt: skip
PAYEE_STRONG_RE = re.compile(r"получател|атрымальник|(?<![а-я])кому|(?<![а-я])каму|бенефициар|контрагент")
AMOUNT_STRONG_RE = re.compile(r"к\s+(?:оплате|перечислению|выплате)|сумма\s+(?:платежа|перевода|к\s)")
AMOUNT_WEAK_RE = re.compile(r"(?<!с )ндс|налог|скидк|остат|долг|задолж|цена|тариф|комисс|без\s")


def field_of(header: str) -> str | None:
    low = _norm(header)
    if not low or len(low) > 60:
        return None
    return next((name for name, rx in HEADER_RULES if rx.search(low)), None)


def _header_row(rows: list[tuple[int, list[Cell]]]) -> int | None:
    """Строка заголовков: не меньше двух знакомых слов, есть сумма, самих сумм в строке нет."""
    best: tuple[int, int] | None = None
    for i, (_, cells) in enumerate(rows[:HEADER_ROWS]):
        names = [field_of(c.text) for c in cells if c.text and c.number is None and not c.formula]
        known = {n for n in names if n}
        if len(known) < 2 or "amount" not in known or any(_is_amount(c) for c in cells):
            continue
        if best is None or len(known) > best[1]:
            best = (i, len(known))
    return best[0] if best else None


def _share(rows: list[tuple[int, list[Cell]]], col: int, test: Callable[[Cell], bool]) -> Decimal:
    cells = [cells[col] for _, cells in rows if col < len(cells) and not cells[col].empty]
    return Decimal(sum(test(c) for c in cells)) / len(cells) if cells else Decimal(0)


def _by_header(header: list[Cell], body: list[tuple[int, list[Cell]]], chosen: int | None) -> dict[str, int]:
    found: dict[str, list[int]] = {}
    for col, cell in enumerate(header):
        name = field_of(cell.text) if cell.text else None
        if name:
            found.setdefault(name, []).append(col)
    out: dict[str, int] = {}
    for name in ("unp", "iban", "currency", "purpose"):
        test = {"unp": _is_unp, "iban": _is_iban}.get(name)
        cols = found.get(name, [])
        if test is not None:
            # «Счёт» бывает и номером счёта на оплату: верим заголовку, когда в колонке и правда счета
            cols = [c for c in cols if _share(body, c, test) >= Decimal("0.5") or _share(body, c, _is_text) == 0]
            cols = [c for c in cols if name == "unp" or _share(body, c, _is_iban) > 0]
        if cols:
            out[name] = cols[0]
    payees = found.get("payee", [])
    strong = [c for c in payees if PAYEE_STRONG_RE.search(_norm(header[c].text))]
    if payees:
        out["payee"] = (strong or payees)[0]
    out.update(_amount_column(found.get("amount", []), header, body, chosen))
    return out


def _amount_column(
    cols: list[int], header: list[Cell], body: list[tuple[int, list[Cell]]], chosen: int | None
) -> dict[str, int]:
    if chosen is not None and chosen in cols:
        return {"amount": chosen}
    cols = [c for c in cols if any(c < len(cells) and not cells[c].empty for _, cells in body)] or cols
    if len(cols) > 1:
        strong = [c for c in cols if AMOUNT_STRONG_RE.search(_norm(header[c].text))]
        plain = [c for c in cols if not AMOUNT_WEAK_RE.search(_norm(header[c].text))]
        pick = strong if len(strong) == 1 else plain if len(plain) == 1 else cols
        if len(pick) > 1:
            # «Сумма» и «Сумма с НДС»: какая из них платёж, решает человек
            raise SheetError("amount_columns", headers=[(c, header[c].text[:60]) for c in pick[:4]])
        cols = pick
    return {"amount": cols[0]} if cols else {}


def _by_content(
    rows: list[tuple[int, list[Cell]]], known: Callable[[str], bool], chosen: int | None
) -> dict[str, int]:
    """Без заголовков: счета и УНП видно по виду, сумма — колонка чисел, получатель — знакомые имена и формы ИП и ООО."""
    width = max((len(cells) for _, cells in rows), default=0)
    out: dict[str, int] = {}
    half = Decimal("0.5")
    for name, test in (("iban", _is_iban), ("unp", _is_unp)):
        cols = [c for c in range(width) if _share(rows, c, test) >= half]
        if cols:
            out[name] = cols[0]
    taken = set(out.values())
    numeric = [c for c in range(width) if c not in taken and _share(rows, c, _is_amount) >= half and not _counter(rows, c)]
    if chosen is not None and chosen in numeric:
        numeric = [chosen]
    if len(numeric) > 1:
        raise SheetError("amount_columns", headers=[(c, f"{chr(65 + c)}") for c in numeric[:4]])
    if numeric:
        out["amount"] = numeric[0]
        taken.add(numeric[0])
    texts = [c for c in range(width) if c not in taken and _share(rows, c, _is_text) >= half]
    if texts:
        rank = {c: _share(rows, c, lambda x: known(x.text) or bool(LEGAL_RE.search(x.text))) for c in texts}
        payee = max(texts, key=lambda c: (rank[c], -c))
        out["payee"] = payee
        rest = [c for c in texts if c != payee]
        if rest:
            out["purpose"] = max(rest, key=lambda c: sum(len(cells[c].text) for _, cells in rows if c < len(cells)))
    return out


def _counter(rows: list[tuple[int, list[Cell]]], col: int) -> bool:
    """Колонка «№ п/п»: 1, 2, 3 по порядку — не суммы."""
    values = [cells[col].text for _, cells in rows if col < len(cells) and not cells[col].empty]
    return len(values) >= 2 and values == [str(i) for i in range(1, len(values) + 1)]


TOTAL_RE = re.compile(r"^(?:итого|всего|усяго|разам|итог|total)(?![а-я])")


# --- разбор целиком -------------------------------------------------------------------------------------------------
def parse(
    data: bytes, mime: str, *, known: Callable[[str], bool] | None = None, amount_col: int | None = None
) -> Sheet:
    """Строки ведомости из файла. `known` — есть ли такой получатель в справочнике (помогает без заголовков);
    `amount_col` — какую из нескольких колонок с суммами выбрал человек."""
    known = known or (lambda _: False)
    hidden_rows: set[int] = set()
    hidden_cols: set[int] = set()
    skipped = 0
    if mime == XLSX_MIME:
        rows, hidden_rows, hidden_cols, skipped = read_xlsx(data)
    else:
        rows = read_csv(data)
    if not rows:
        raise SheetError("not_table")
    head = _header_row(rows)
    body = rows[head + 1 :] if head is not None else rows
    # предел — до разбора колонок: тысячи строк целиком не читаем
    if len(body) > MAX_ROWS + HEADER_ROWS or sum(_looks_paid(cells) for _, cells in body) > MAX_ROWS:
        raise SheetError("too_many_rows")
    columns = _by_header(rows[head][1], body, amount_col) if head is not None else _by_content(body, known, amount_col)
    if "amount" not in columns:
        raise SheetError("no_amount")
    if not {"payee", "unp", "iban"} & set(columns):
        raise SheetError("no_payee")
    if hidden := [name for name, col in columns.items() if col in hidden_cols]:
        raise SheetError("hidden_column", field=sorted(hidden)[0])
    sheet = Sheet(columns=columns, sheets_skipped=skipped)
    if head is not None:
        sheet.headers = {name: rows[head][1][col].text for name, col in columns.items()}
    used = set(columns.values())
    other = [c.text for _, cells in rows[: head or 0] for c in cells if c.text]
    other += [c.text for _, cells in body for i, c in enumerate(cells) if i not in used and _is_text(c)]
    sheet.aside = "\n".join(other)[:4000]
    for n, cells in body:
        _take(sheet, n, cells, n in hidden_rows)
    if len(sheet.rows) > MAX_ROWS:
        raise SheetError("too_many_rows")
    if not sheet.rows:
        raise SheetError("no_rows")
    return sheet


def _looks_paid(cells: list[Cell]) -> bool:
    return sum(not c.empty for c in cells) >= 2


def _take(sheet: Sheet, n: int, cells: list[Cell], hidden: bool) -> None:
    def cell(name: str) -> Cell:
        col = sheet.columns.get(name)
        return cells[col] if col is not None and col < len(cells) else EMPTY

    amount_cell = cell("amount")
    texts = [c.text for c in cells if c.text and c.number is None]
    if texts and TOTAL_RE.match(_norm(texts[0])) and not _is_unp(cell("unp")) and not _is_iban(cell("iban")):
        value, _ = read_amount(amount_cell)
        if value is None:
            value = next((v for v, _ in (read_amount(c) for c in cells) if v is not None), None)
        if sheet.total is None and value is not None:
            sheet.total, sheet.total_row = value, n
        return
    used = [cell(name) for name in ("payee", "unp", "iban", "amount", "purpose")]
    if all(c.empty for c in used):
        return  # строка примечаний: ни получателя, ни суммы
    if not sheet.rows and field_of(amount_cell.text) == "amount" and not re.search(r"[0-9]", amount_cell.text):
        return  # вторая строка шапки
    row = SheetRow(n=n)
    row.payee, row.purpose = cell("payee").text, cell("purpose").text
    row.unp, row.iban = _digits(cell("unp")), compact(cell("iban").text)
    row.amount, problem = read_amount(amount_cell)
    row.amount_text = amount_cell.text[:40]
    if hidden:
        row.problems.append("hidden_row")
    if any(c.odd for c in cells):
        row.problems.append("odd_text")
    if any(c.formula for c in used) or any(_risky(c) for c in (cell("payee"), cell("purpose"))):
        row.problems.append("formula")
    elif problem:
        row.problems.append(problem)
    if not row.payee and not row.unp and not row.iban:
        row.problems.append("payee_missing")
    if row.unp and not unp_checksum_ok(row.unp):
        row.problems.append("unp_bad")
    if row.iban and not iban_checksum_ok(row.iban):
        row.problems.append("iban_bad")
    if "purpose" in sheet.columns and not row.purpose and not cell("purpose").formula:
        row.problems.append("purpose_missing")
    if len(row.purpose) > MAX_PURPOSE:
        row.problems.append("purpose_long")
    currency = cell("currency")
    if currency.text and _norm(currency.text) not in ("byn", "бел руб", "бел. руб", "белорусский рубль", "руб", "br"):
        row.problems.append("currency")
    sheet.rows.append(row)


def _risky(cell: Cell) -> bool:
    """Текст, который таблица приняла бы за формулу: «=…», «@…», «+SUM(…)», «-2+3»."""
    return bool(re.match(r"^[=@]|^[+\-](?=[\w(@=])", cell.text)) and not re.match(r"^[+\-]?\d[\d\s.,]*$", cell.text)
