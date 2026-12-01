"""Точка входа для uvicorn: `uvicorn apps.mockbank_tz.main:app`."""

from apps.mockbank_tz.app import create_app

app = create_app()
