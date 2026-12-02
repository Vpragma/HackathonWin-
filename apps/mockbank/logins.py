"""Вход в банк (docs/21, раздел 1.1): гость, готовый клиент по паролю, демо-вход дома.

    GET  /v1/auth/options          — что показать на экране входа
    POST /v1/auth/demo-login       — дома: одной кнопкой, без пароля; на сайте по ссылке — 404
    POST /v1/auth/guest-login      — на сайте: новый гость со своей копией выбранного готового клиента («Войти как»)
    POST /v1/auth/password-login   — на сайте: готовый клиент по паролю из окружения сервера

Паролей нет ни в коде, ни в данных банка, ни в журнале. Пять неверных попыток подряд — пауза. Регистрации, почты и
телефонов нет: данных посетителя банк не собирает.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from apps.common import bank as c
from apps.common.bank import BankError, BankErrorCode
from apps.common.gate import ADDR_HEADER, Gate, same
from apps.common.settings import Settings
from apps.mockbank import guests, stand, views
from apps.mockbank.core import BankCore

E = BankErrorCode


class DemoLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: str = Field(default="main", pattern=r"^[a-z][a-z0-9_]{0,23}$")


class GuestLogin(BaseModel):
    """Гость выбирает, кем войти (экран «Войти как»): получает свою копию данных этого готового клиента."""

    model_config = ConfigDict(extra="forbid")

    profile: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,23}$")


class PasswordLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    password: str = Field(min_length=1, max_length=200)


def ready_profiles(core: BankCore) -> list[dict[str, str]]:
    """Готовые учебные клиенты для экрана входа: логин, имя, дело одной строкой. Гости и участники стенда — не здесь."""
    return [
        {"login": cl.profile, "name": cl.display_name, "about": getattr(cl, "about", "") or ""}
        for cl in core.data.clients
        if cl.profile and not cl.profile[-1].isdigit()
    ]


def _fail(status: int, code: str, message: str, **details: Any) -> JSONResponse:
    headers = {"Retry-After": str(details["wait_s"])} if "wait_s" in details else None
    body = {"error": {"code": code, "message": message, "field": None, "details": details}}
    return JSONResponse(body, status_code=status, headers=headers)


def install_logins(app: FastAPI, core: BankCore, settings: Settings) -> Gate:
    gate = Gate()
    public = settings.is_public
    ttl = timedelta(hours=settings.guest_ttl_h)

    def guests_in() -> bool:
        return public and settings.guests_max > 0 and guests.is_open(core, settings.guests_open)

    if public and not guests_in():
        stand.remove_clients(core, guests.ids(core))  # вход закрыт: кто успел войти до перезапуска, выходит

    def closed() -> BankError:
        return BankError(E.NOT_FOUND, "Нет такого маршрута", details={"entity": "route"})

    def entered(got: tuple[Any, dict[str, str], Any]) -> c.LoginResult:
        client, tokens, expires = got
        return c.LoginResult(access_token=tokens["access"], sign_token=tokens["sign"], phone_token=tokens["phone"],
                             expires_at=expires, client=views.client_profile(client))  # fmt: skip

    @app.get("/v1/auth/options", tags=["auth"])
    def options() -> dict[str, Any]:
        left = max(0, settings.guests_max - len(guests.ids(core))) if public else 0
        return {
            "public": public,
            "guest": {"open": guests_in(), "left": left, "closed": public and not guests_in()},
            "password": public and settings.password("client") is not None,
            "clients": ready_profiles(core),
        }

    @app.post("/v1/auth/demo-login", response_model=c.LoginResult, tags=["auth"])
    def demo_login(body: DemoLogin | None = Body(default=None)) -> c.LoginResult:
        if public:
            raise closed()
        profile = (body or DemoLogin()).profile
        if profile not in {p["login"] for p in ready_profiles(core)}:
            raise BankError(E.INVALID_REQUISITES, "Нет такого демо-клиента", field="profile",
                            details={"reason": "format"})  # fmt: skip
        return entered(core.login(profile))

    @app.post("/v1/auth/guest-login", response_model=c.LoginResult, tags=["auth"])
    def guest_login(body: GuestLogin | None = Body(default=None)):
        if not public:
            raise closed()
        if not guests_in():
            return _fail(403, "GUESTS_CLOSED", "Тестирование закрыто")
        try:
            origin = (body or GuestLogin()).profile
            if origin is not None and origin not in {p["login"] for p in ready_profiles(core)}:
                raise BankError(E.INVALID_REQUISITES, "Нет такого клиента", field="profile",
                                details={"reason": "format"})  # fmt: skip
            return entered(guests.enter(core, limit=settings.guests_max, ttl=ttl, origin=origin))
        except guests.GuestsFull:
            return _fail(429, "GUESTS_FULL", "Гостей сейчас слишком много: мест нет", limit=settings.guests_max)

    @app.post("/v1/auth/password-login", response_model=c.LoginResult, tags=["auth"])
    def password_login(body: PasswordLogin, request: Request):
        if not public:
            raise closed()
        secret = settings.password("client")
        if secret is None:
            return _fail(403, "LOGIN_CLOSED", "Вход по паролю не настроен")
        addr = request.headers.get(ADDR_HEADER, "") or "-"
        # Неизвестный логин и неверный пароль выглядят одинаково; пауза — одна на оба случая.
        login = body.login if body.login in {p["login"] for p in ready_profiles(core)} else "?"
        wait = gate.wait_s(login, addr)
        if wait:
            return _fail(429, "LOGIN_PAUSE", "Слишком много неверных попыток: пауза", wait_s=wait)
        if not same(body.password, secret) or login == "?":
            gate.failed(login, addr)
            return _fail(401, "LOGIN_FAILED", "Логин или пароль не подошли")
        gate.passed(login, addr)
        return entered(core.login(login))

    return gate
