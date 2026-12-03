"""Сотрудник банка код у клиента не спрашивает — за этим следит код, а не обещание (docs/20, правила безопасности пульта).

Сообщение сотрудника, в котором он просит назвать код из SMS, пароль, ПИН или цифры с карты, клиенту не уходит.
Предупреждение «код никому не называйте» и подсказка «введите код в карточке подписи» — не просьба. Ошибка в сторону
осторожности дешёвая: сотрудник увидит отказ и скажет иначе.

И обратное: код или пароль, который клиент написал сам, сотруднику не показывается и в выгрузку не попадает (`hide_codes`).
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re

from apps.agent.privacy.labeler import CARD_RE

# «код назначения», «код валюты», «код ошибки» — слова банка, а не секрет
_PRIVATE = (
    r"(?:код(?:а|у|ом|е|ы|ов|ами|ик\w*)?(?!\s+(?:назначени|валют|плат[её]ж|банк|ошибк|операци|стран|бюджет|статус|вид|окэд|отделени))"
    r"|смс\w*|sms|парол\w*|pin|пин(?:[ -]?код\w*)?|cvv2?|cvc2?|цифр\w*\s+(?:из|с)\s+(?:сообщ|смс|sms|карт|оборот)\w*)(?!\w)"
)
# просьба: «назовите», «пришлите», «продиктуйте», «скажите», «назавіце»
_PERFECT = (
    r"(?:(?:назов|сообщ|скаж|пришл|напиш|подскаж|покаж|перешл|укаж|прочт|повтор|вышл)и(?:те)?"
    r"|(?:продикту|да|переда|прочита|перепиши)й?(?:те)?|(?:отправ|озвуч|скин|брос)ь(?:те)?"
    r"|назавіце|скажыце|дашліце|паведаміце|перадайце)"
)
# вежливый вопрос: «не подскажете код?», «назовёте?»
_FUTURE = r"(?:назов|сообщ|скаж|пришл|подскаж|продикту|переда|отправ|перешл|вышл)(?:ёте|ете|ите|ёшь|ешь|ишь|дите)"
_IMPERFECT = r"(?:называ|сообща|присыла|отправля|диктуй?|дава|показыва|передава|высыла|говори|пиши|озвучива|зачитыва)(?:й|йте|те)?"
_INFINITIVE = (
    r"(?:назвать|сообщить|сказать|прислать|отправить|написать|продиктовать|дать|передать|подсказать|показать|переслать|"
    r"указать|озвучить|прочитать|скинуть|выслать)"
)
_ENTER = r"(?:введи(?:те)?|вводи(?:те)?|ввести|набери(?:те)?)"

_GAP = r"\W+(?:[\w-]+\W+){0,5}?"
_CALM = re.compile(r"(?<!\w)(?:не|ни|никому|никогда|нельзя|мошенник\w*|обман\w*)(?!\w)", re.IGNORECASE)
_PLACE = re.compile(r"карточк|интернет-банк|окн[оае]|экран|приложени", re.IGNORECASE)


def _near(verb: str) -> re.Pattern[str]:
    """Глагол и секрет рядом, в любом порядке."""
    return re.compile(
        rf"(?<!\w)(?P<no>не\s+)?{verb}(?!\w){_GAP}{_PRIVATE}|(?<!\w){_PRIVATE}{_GAP}(?P<no2>не\s+)?{verb}(?!\w)", re.IGNORECASE
    )


_RE_PERFECT, _RE_FUTURE = _near(_PERFECT), _near(_FUTURE)
_RE_IMPERFECT, _RE_INFINITIVE, _RE_ENTER = _near(_IMPERFECT), _near(_INFINITIVE), _near(_ENTER)
_RE_WHICH = re.compile(rf"(?<!\w)(?:какой|какие|каков\w*|что\s+за|які){_GAP}{_PRIVATE}", re.IGNORECASE)


def _asks(part: str) -> bool:
    if any(not (m.group("no") or m.group("no2")) for m in _RE_PERFECT.finditer(part)):
        return True
    if _RE_FUTURE.search(part):
        return True
    if _RE_ENTER.search(part) and not _PLACE.search(part) and not _CALM.search(part):
        return True
    if _CALM.search(part):
        return False
    return bool(_RE_IMPERFECT.search(part) or _RE_INFINITIVE.search(part) or _RE_WHICH.search(part))


def asks_code(text: str) -> bool:
    """Сотрудник просит у клиента код, пароль или ПИН."""
    return any(_asks(part) for part in re.split(r"[.!?;\n]+", text or ""))


# --- что написал клиент: код и пароль не видит ни сотрудник, ни выгрузка ------------------------------------------------
HIDDEN = "[СКРЫТО]"
CODE_MARK = "[КОД]"
_SECRET_WORD = re.compile(
    r"(?<!\w)(?:парол\w*|password|pass|логин\w*|login|пин(?:[ -]?код\w*)?|pin|cvv2?|cvc2?|otp|код(?:а|у|ом|е|ы)?|code|смс|sms|токен\w*|token)(?!\w)",
    re.IGNORECASE,
)
_LOOKS_SECRET = re.compile(r"[A-Za-z0-9]")
_LABEL = re.compile(r"\[[А-ЯЁA-Z_0-9]+\]")  # «[КОД]», «[КОНТРАГЕНТ_1]»: уже скрыто
_ONLY_CODE = re.compile(r"^\D{0,3}\d{3}[ -]?\d{3}\D{0,3}$")
_SIX = re.compile(r"(?<![\d.,])\d{6}(?![\d]|[.,]\d|\s*(?:byn|руб|бел|р\.|коп|usd|eur|rub))", re.IGNORECASE)
_NOT_CODE = re.compile(r"(?:№|номер\w*|сч[её]т\w*|документ\w*|договор\w*|сумм\w*|(?<!\w)на)\s*$", re.IGNORECASE)
_PAY = re.compile(r"(?:заплат|оплат|перечисл|переве[дс]|аплац|заплац|пераве|сумм|плат[её]ж)\w*", re.IGNORECASE)
_AFTER = 5  # столько слов после «пароль» могут быть самим паролем


def hide_codes(text: str) -> str:
    """Реплика клиента без кодов и паролей: одноразовый код — шесть цифр, пароль — слово после «пароль». Сумма, номер
    документа и дата остаются."""
    from apps.agent.core import intent

    out = CARD_RE.sub("[КАРТА]", intent.redact_codes(text or ""))
    if _ONLY_CODE.match(out.strip()):
        return CODE_MARK
    if not _PAY.search(out):
        out = _SIX.sub(lambda m: m.group(0) if _NOT_CODE.search(out[: m.start()]) else CODE_MARK, out)
    parts: list[str] = []
    at = 0
    for word in _SECRET_WORD.finditer(out):
        if word.end() <= at:
            continue
        parts.append(out[at : word.end()])
        rest = re.split(r"(\s+)", out[word.end() :])
        hidden = 0
        while rest and hidden < _AFTER:
            piece = rest.pop(0)
            if piece.strip(" \t\n:=—–-.,;!?"):
                hidden += 1
                bare = _LABEL.sub("", piece)
                if _LOOKS_SECRET.search(bare) and not _SECRET_WORD.search(bare):  # «коды из SMS» — слово, а не код
                    piece = HIDDEN
            parts.append(piece)
        at = len(out) - len("".join(rest))
    parts.append(out[at:])
    return "".join(parts)
