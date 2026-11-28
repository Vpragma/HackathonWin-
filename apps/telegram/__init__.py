"""Telegram-бот — тонкий клиент помощника (BACKLOG 4.6, Р-46). Зона devops.

Подписать в боте нельзя: только ссылка на карточку подписи в интернет-банке. Привязка чата — одноразовым кодом
из интернет-банка; текстом «я ИП такой-то» привязаться нельзя. Живого запуска нет, пока нет HW_TELEGRAM_TOKEN.
Подключение к сервису помощника: `from apps.telegram import install; install(app)`.
"""

from apps.telegram.router import install

__all__ = ["install"]
