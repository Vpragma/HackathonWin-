"""Фото счёта (docs/14, раздел 1, пункт 2; 9.2): снимок читает модель, которая видит картинки; без ключа и сети —
по записанному ответу с пометкой «ответ из записи». Не счёт — одна строка, платежа нет.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.invoices import vision
from apps.agent.invoices.pay import OPERATION as PAY_INVOICE_FILE
from apps.agent.invoices.store import AttachmentStore
from apps.agent.tools.wave2.tests.conftest import Harness, make_bank_a

ROOT = Path(__file__).resolve().parents[4]
DEMO = ROOT / "demo" / "invoices"


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    harness = make_bank_a(tmp_path)
    harness.registry.register(PAY_INVOICE_FILE)
    return harness


def attach_photo(h: Harness, name: str) -> None:
    h.session.attachment = AttachmentStore().add(
        owner="client_main", session_id="ses_w2", name=name, mime="image/jpeg", data=(DEMO / name).read_bytes()
    )
    h.session.message = "Оплати этот счёт"


def test_demo_photos_have_recorded_answers() -> None:
    for name in ("02-schet-steklodekor-foto.jpg", "05-ne-schet.jpg"):
        assert vision.recorded((DEMO / name).read_bytes()) is not None, name


async def test_photo_of_an_invoice_is_read_from_the_record_and_becomes_a_draft(h: Harness) -> None:
    attach_photo(h, "02-schet-steklodekor-foto.jpg")
    r = await h.run("create_payment_from_file")
    assert r.document is not None, r.error
    assert str(r.document.amount) == "286.40"
    assert "Стеклодекор" in r.document.payee.name
    # снимок прочитан по записи: в журнале — пометка «ответ из записи»
    assert any("ответ из записи" in (e.result_brief or "") for e in h.journal.by_trace(h.log.trace_id))


async def test_picture_that_is_not_an_invoice_gives_one_line_and_no_payment(h: Harness) -> None:
    attach_photo(h, "05-ne-schet.jpg")
    r = await h.run("create_payment_from_file")
    assert r.document is None
    assert r.summary_lines and r.summary_lines[0].startswith("Это не счёт на оплату")


async def test_photo_without_record_and_without_vision_is_an_honest_error(h: Harness) -> None:
    h.session.attachment = AttachmentStore().add(
        owner="client_main",
        session_id="ses_w2",
        name="new.png",
        mime="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"x" * 64,
    )
    r = await h.run("create_payment_from_file")
    assert r.status == "error" and r.error is not None and r.error.code == "INVOICE_FILE_NO_VISION"


class _Block:
    def __init__(self, **kw: object) -> None:
        self.__dict__.update(kw)


class _FakeVisionClient:
    """Клиент модели с картинками: на снимок отвечает вызовом invoice_fields."""

    def __init__(self) -> None:
        self.calls = 0
        self.messages = self

    def with_options(self, **_: object) -> _FakeVisionClient:
        return self

    async def create(self, **kwargs: object) -> object:
        self.calls += 1
        fields = {
            "payee_name": {"value": "ООО «Белмебельторг»", "confident": True},
            "unp": {"value": "991000045", "confident": True},
            "amount": {"value": "120,00", "confident": False},
            "iban": {"value": "", "confident": False},
        }
        block = _Block(type="tool_use", name="invoice_fields",
                       input={"is_invoice": True, "fields": fields, "all_text": "Счёт № 9"})  # fmt: skip
        return _Block(content=[block], usage=_Block(input_tokens=900, output_tokens=120))


class _FakeClaude:
    name = "claude"
    model = "claude-haiku-5-5"

    def __init__(self) -> None:
        self._client = _FakeVisionClient()

    async def complete(self, req):  # noqa: ANN001 — модель в этом тесте не нужна: файл вызывает код
        raise AssertionError("модель для текста не нужна")

    async def health(self) -> str:
        return "рабочий"


def test_new_photo_is_read_by_the_vision_model_and_shown_in_what_the_model_saw(tmp_path: Path) -> None:
    from apps.agent.tests.conftest import make_service

    fake = _FakeClaude()
    svc = make_service(tmp_path, provider=fake)
    png = b"\x89PNG\r\n\x1a\n" + b"y" * 128
    with svc.client:
        up = svc.client.post("/v1/attachments", files={"file": ("new.png", png, "image/png")},
                             headers=svc.auth(svc.main.access_token)).json()  # fmt: skip
        body = {"message": "", "session_id": up["session_id"], "attachment_id": up["attachment_id"]}
        resp = svc.client.post("/v1/chat", json=body, headers=svc.auth(svc.main.access_token)).json()
        llm = svc.client.get(f"/v1/traces/{resp['trace_id']}/llm", headers=svc.auth(svc.main.access_token)).json()
    assert fake._client.calls == 1  # одна попытка распознавания на файл
    assert resp.get("error", {}) is None or (resp.get("error") or {}).get("code") != "INVOICE_FILE_NO_VISION"
    assert any(x.get("purpose") == "invoice_image" for x in llm)
    assert "снимок счёта" in svc.journal_text()
