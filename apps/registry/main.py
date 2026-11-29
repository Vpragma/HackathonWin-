"""Точка входа для uvicorn: `uvicorn apps.registry.main:app`."""

from apps.registry.app import create_app

app = create_app()
