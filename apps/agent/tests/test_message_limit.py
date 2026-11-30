"""Предел сообщения — один на сайте, в помощнике и на экране (круг 2 проверяющих, Б-22)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from apps.agent.guests import MAX_MESSAGE, Guests
from apps.common.agent_response import ChatRequest
from apps.common.settings import Settings

ROOT = Path(__file__).resolve().parents[3]


class Who:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id


def limit(client_id: str, **env: object) -> int:
    guests = Guests.__new__(Guests)
    guests.settings = Settings(**env)
    return guests.max_message(Who(client_id))


def test_screen_is_told_the_limit(svc):
    mode = svc.client.get("/v1/assistant/mode", headers=svc.auth(svc.main.access_token)).json()
    assert mode["max_message"] == MAX_MESSAGE == 4000


def test_limit_is_the_smallest_of_the_site_and_the_guest(monkeypatch):
    monkeypatch.setattr(Settings, "is_public", property(lambda self: True))
    assert limit("cl_main") == 1000
    assert limit("cl_guest5") == 1000
    assert limit("cl_guest5", HW_GUEST_MAX_LEN=400) == 400
    assert limit("cl_main", HW_PUBLIC_MAX_MESSAGE=250, HW_GUEST_MAX_LEN=400) == 250
    monkeypatch.setattr(Settings, "is_public", property(lambda self: False))
    assert limit("cl_main") == 4000
    assert limit("cl_guest5", HW_GUEST_MAX_LEN=400) == 400


@pytest.mark.parametrize("value", [None, "350"])
def test_the_site_gate_and_the_assistant_read_the_same_number(monkeypatch, value):
    sys.path.insert(0, str(ROOT / "scripts"))
    import serve

    if value is None:
        monkeypatch.delenv("HW_PUBLIC_MAX_MESSAGE", raising=False)
    else:
        monkeypatch.setenv("HW_PUBLIC_MAX_MESSAGE", value)
    assert Settings().public_max_message == serve.PublicLimits.from_env().max_message


def test_the_assistant_takes_exactly_that_much():
    ChatRequest(message="я" * MAX_MESSAGE)
    with pytest.raises(ValueError):
        ChatRequest(message="я" * (MAX_MESSAGE + 1))
