FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY pyproject.toml README.md ./
COPY lead_radar ./lead_radar
RUN pip install .
VOLUME /app/data
CMD ["lead-radar", "run"]
