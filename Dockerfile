FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# git нужен pip, чтобы поставить зависимость humanizer-ru прямо из GitHub
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY lead_radar ./lead_radar
RUN pip install .
VOLUME /app/data
CMD ["lead-radar", "run"]
