"""Точка входа для uvicorn: `uvicorn apps.agent.main:app --port <HW_PORT_BASE+1>`."""

from apps.agent.app import create_app

app = create_app()
