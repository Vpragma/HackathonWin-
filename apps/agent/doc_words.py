"""Каким словом назвать документ: заявка — заявкой, справка — справкой, инструкция — инструкцией, а не «платежом».

Слова и их формы — в `texts/agent.ru.json`, раздел `doc_words` (тем же разделом пользуется экран). Вид документа —
из данных банка: тип, вид заявки (`details.kind`) и название, если банк называет документы по-своему.
"""

from __future__ import annotations

from typing import Any

from apps.agent import texts

FORMS = ("nom", "gen", "dat", "acc")


def key(doc: Any) -> str:
    """Ключ слова: своё название банка («Платёжная инструкция») → вид заявки → тип документа."""
    doc_type = str(getattr(doc, "type", "") or "other")
    title = str(getattr(doc, "title", "") or "").lower()
    for piece in texts.node("doc_words.own"):
        if piece in title:
            return f"own.{piece}"
    details = getattr(doc, "details", None)
    if not isinstance(details, dict):
        details = {}
    kind = str(details.get("kind") or "") if doc_type == "request" else ""
    if kind.startswith("certificate"):
        kind = "certificate"
    if kind and texts.has(f"doc_words.forms.request_{kind}"):
        return f"request_{kind}"
    action = str(details.get("action") or "") if doc_type == "card_action" else ""
    if action and texts.has(f"doc_words.forms.card_action_{action}"):
        return f"card_action_{action}"  # «блокировка карты», «новый лимит карты» — а не «заявка по карте»
    return doc_type if texts.has(f"doc_words.forms.{doc_type}") else "other"


def forms(doc: Any) -> dict[str, str]:
    """«заявка», «заявки», «заявке», «заявку», «заявкой» и род."""
    k = key(doc)
    raw = texts.node("doc_words.own")[k[4:]] if k.startswith("own.") else texts.node(f"doc_words.forms.{k}")
    parts = str(raw).split("|")
    return {**dict(zip(FORMS, parts[:4], strict=True)), "gender": parts[4], "ins": parts[5]}


def values(doc: Any) -> dict[str, str]:
    """Подстановки для фраз: {doc}, {doc_cap}, {doc_gen}, {doc_dat}, {doc_acc} и согласованные слова."""
    w = forms(doc)
    out = {"doc": w["nom"], "doc_cap": w["nom"][:1].upper() + w["nom"][1:]}
    out.update({f"doc_{f}": w[f] for f in ("gen", "dat", "acc", "ins")})
    for name, by_gender in texts.node("doc_words.agree").items():
        out[f"doc_{name}"] = by_gender[w["gender"]]
    return out


def unknown() -> dict[str, str]:
    """Документа под рукой нет — «документ»: назвать его чужим видом хуже, чем не назвать."""
    return values(None)
