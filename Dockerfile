FROM python:3.11.9-slim

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY scripts ./scripts
COPY data/sample_calls.jsonl ./data/sample_calls.jsonl

RUN pip install --no-cache-dir .

ENTRYPOINT ["yubi-audit", "run", "--input", "data/sample_calls.jsonl", "--out", "reports"]
