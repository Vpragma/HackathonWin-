"""Точка входа для uvicorn: `uvicorn apps.mockbank.main:app`."""

from apps.mockbank.app import create_app

app = create_app()
