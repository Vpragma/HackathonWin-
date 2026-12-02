from types import SimpleNamespace

from apps.agent.core.orchestrator import Orchestrator
from apps.agent.invoices.tests.test_invoice_photo import _FakeClaude


def test_tz_photo_stays_inside_bank_even_in_cloud_text_demo():
    provider = _FakeClaude()
    run = SimpleNamespace(ident=SimpleNamespace(bank="tz"), provider=provider)
    context = SimpleNamespace(settings=SimpleNamespace(tz_cloud_model=True), provider=provider)
    assert Orchestrator._image_reader(context, run) is None
    assert provider._client.calls == 0
