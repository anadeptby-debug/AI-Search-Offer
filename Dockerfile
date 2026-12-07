FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_DEFAULT_TIMEOUT=60
# git нужен pip, чтобы поставить зависимость humanizer-ru прямо из GitHub
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# pyaes (зависимость Telethon) публикуется только исходниками: в изолированной сборке pip
# он может зависнуть на часы. Ставим его заранее без изоляции — отдельным слоем, он кэшируется.
RUN pip install --upgrade pip setuptools wheel \
    && pip install --no-build-isolation pyaes
COPY pyproject.toml README.md ./
COPY lead_radar ./lead_radar
RUN pip install .
VOLUME /app/data
CMD ["lead-radar", "run"]
