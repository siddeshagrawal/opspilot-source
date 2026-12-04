FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/tmp \
    DEPLOYMENT_MODE=hosted ZERO_API_SPEND=true EXECUTION_MODE=dry_run OPSPILOT_MODE=deterministic \
    OPSPILOT_DATA_DIR=/var/lib/opspilot OPSPILOT_INDEX_DIR=/var/lib/opspilot/knowledge \
    OPSPILOT_API_URL=http://127.0.0.1:8000 PORT=8501 LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
WORKDIR /app
COPY pyproject.toml requirements.lock README.md ./
COPY opspilot ./opspilot
COPY scripts ./scripts
COPY knowledge_base ./knowledge_base
COPY docs ./docs
COPY evals ./evals
COPY .streamlit/config.toml ./.streamlit/config.toml
RUN pip install -r requirements.lock && mkdir -p /var/lib/opspilot && chown -R 10001:10001 /var/lib/opspilot
USER 10001:10001
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 CMD ["python","-m","scripts.container_health"]
STOPSIGNAL SIGTERM
CMD ["python","-m","scripts.container_start"]
