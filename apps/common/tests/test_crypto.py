"""Шифрование при хранении (запись 02.12 07:30, блок 2): на диске нет открытого текста реплики, без ключа не прочитать."""

from __future__ import annotations

import json

import pytest

from apps.agent.invoices.store import AttachmentStore
from apps.agent.obs.journal import Journal
from apps.common import crypto
from apps.common.settings import load_settings
from apps.mockbank.store import Store

pytestmark = pytest.mark.security

SAID = "заплати Ромашке 1250 за аренду склада на Притыцкого"
OTHER_KEY = crypto.Box(bytes(32 * [7]))


def disk_bytes(folder) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


def test_box_round_trip_and_tamper():
    b = crypto.box()
    sealed = b.seal(SAID)
    assert sealed.startswith(crypto.PREFIX) and "Ромашк" not in sealed
    assert b.seal(SAID) != sealed  # новый nonce на каждую запись
    assert b.open(sealed) == SAID
    assert b.open('{"старая": "запись"}') == '{"старая": "запись"}'  # записи до шифрования читаются
    with pytest.raises(crypto.DataKeyError):
        OTHER_KEY.open(sealed)
    broken = sealed[:-6] + ("A" if sealed[-6] != "A" else "B") + sealed[-5:]
    with pytest.raises(crypto.DataKeyError):
        b.open(broken)


def test_key_formats():
    raw = crypto.new_key()
    assert len(crypto.parse_key(raw)) == 32
    assert len(crypto.parse_key("ab" * 32)) == 32
    with pytest.raises(crypto.DataKeyError):
        crypto.parse_key("короткий")


def test_journal_on_disk_has_no_plain_text(tmp_path):
    journal = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    for n in range(3):
        journal.emit(trace_id=f"tr_{n}", session_id="s", user="cl_main", turn=n, channel="web",
                     event="user_message", actor="user", input={"text": SAID})  # fmt: skip
    journal.close()
    raw = disk_bytes(tmp_path)
    assert raw and "аренду склада".encode() not in raw and "Притыцкого".encode() not in raw

    again = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    assert again.by_trace("tr_1")[0].input["text"].endswith("аренду склада на Притыцкого")
    assert again.verify().ok  # цепочка отпечатков считается по открытому тексту и сходится
    texts = [row[0] for row in again.select("SELECT json_extract(body,'$.input.text') FROM events")]
    assert len(texts) == 3 and all("аренду склада" in t for t in texts)
    lines = crypto.read_text(tmp_path / "agent" / "journal.jsonl").splitlines()
    assert len(lines) == 3 and json.loads(lines[0])["input"]["text"].endswith("Притыцкого")
    again.close()

    with pytest.raises(crypto.DataKeyError):  # без ключа — не прочитать
        Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors", box=OTHER_KEY).by_trace("tr_1")


def test_bank_store_on_disk_has_no_plain_text(tmp_path):
    store = Store(tmp_path / "bank.sqlite")
    doc = json.dumps({"payee": "ООО Ромашка", "purpose": "аренда склада"}, ensure_ascii=False)
    store.save_many([("document", "d1", doc)])
    store.replace_all([("document", "d2", doc)], {"x": "1"})
    store.close()
    assert "Ромашка".encode() not in disk_bytes(tmp_path)
    again = Store(tmp_path / "bank.sqlite")
    assert again.load() == {"document": [doc]}
    again.close()
    with pytest.raises(crypto.DataKeyError):
        Store(tmp_path / "bank.sqlite", box=OTHER_KEY).load()


def test_server_without_key_does_not_start(monkeypatch):
    monkeypatch.delenv("HW_TESTING", raising=False)
    monkeypatch.delenv("HW_DATA_KEY", raising=False)
    public = load_settings(HW_PUBLIC=True, HW_DATA_KEY=None)
    with pytest.raises(crypto.DataKeyError, match="HW_DATA_KEY"):
        crypto.box(public)
    keyed = load_settings(HW_PUBLIC=True, HW_DATA_KEY=crypto.new_key())
    assert crypto.box(keyed).open(crypto.box(keyed).seal("ок")) == "ок"


def test_invoice_file_is_forgotten_after_reading():
    att = AttachmentStore().add(owner="c", session_id="s", name="счёт.pdf", mime="application/pdf", data=b"%PDF-1.4 x")
    size, digest = att.size, att.sha256
    att.forget()
    assert att.data == b"" and att.size == size and att.sha256 == digest
