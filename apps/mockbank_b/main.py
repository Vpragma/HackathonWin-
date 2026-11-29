"""Точка входа для uvicorn: `uvicorn apps.mockbank_b.main:app`."""

from apps.mockbank_b.app import create_app

app = create_app()
