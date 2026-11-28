"""Паспорт платежа, «Почему так?» и выгрузка журнала. Зона devops (решение Р-46).

Подключение к приложению помощника — одной строкой: `from apps.agent.explain.views import install; install(app)`.
"""

from apps.agent.explain.views.routes import install, router

__all__ = ["install", "router"]
