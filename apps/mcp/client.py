"""Клиент API помощника для MCP-сервера: тот же путь, что у чата, с каналом mcp."""

from __future__ import annotations

from typing import Any

import httpx

CHANNEL = "mcp"


class AgentClient:
    """HTTP-клиент помощника. `http` подменяется в тестах (TestClient сервиса внутри процесса)."""

    def __init__(self, http: httpx.Client, base_url: str, access_token: str) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self._token = access_token  # только в заголовок; в ответы и журнал не попадает

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "X-Channel": CHANNEL}

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        try:
            resp = self.http.request(method, self.base_url + path, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            return 0, {"error": {"code": "BANK_UNAVAILABLE", "what": str(type(exc).__name__)}}
        try:
            return resp.status_code, resp.json()
        except ValueError:
            return resp.status_code, {"detail": resp.text[:300]}

    def capabilities(self) -> tuple[int, Any]:
        return self._call("GET", "/v1/capabilities")

    def operation(self, name: str, arguments: dict[str, Any], session_id: str | None) -> tuple[int, Any]:
        """Одна операция реестра по имени (POST /v1/operations/{name}, задача dev-agent t7734)."""
        body = {"arguments": arguments, "session_id": session_id, "channel": CHANNEL}
        return self._call("POST", f"/v1/operations/{name}", body)

    def chat(self, message: str, session_id: str | None) -> tuple[int, Any]:
        body: dict[str, Any] = {"message": message, "channel": CHANNEL}
        if session_id:
            body["session_id"] = session_id
        return self._call("POST", "/v1/chat", body)

    def redact(self, text: str) -> str:
        """Пропуск сервера не должен появиться в ответе ни при каких условиях."""
        return text.replace(self._token, "***") if self._token else text
