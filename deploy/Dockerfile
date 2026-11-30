# Сайт по ссылке: все сервисы в одном процессе, наружу один порт (docs/21, раздел 1.4).
# Секретов здесь нет и быть не может: они приходят из настроек сервера при запуске.
FROM python:3.12-slim
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 MALLOC_ARENA_MAX=2
ENV HW_PUBLIC=1 HW_PROFILE=public PORT=8080 AGENT_LLM_BUDGET_USD=10
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-input -r requirements.txt
COPY . .
RUN python -m compileall -q apps scripts evals || true
EXPOSE 8080
CMD ["python", "-m", "apps.site"]
