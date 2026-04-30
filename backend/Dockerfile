FROM python:3.11-slim

WORKDIR /app

# System deps for psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN chmod +x entrypoint.sh

EXPOSE 8000

# Override PROCESS_TYPE in each Railway service:
#   web    → PROCESS_TYPE=web    (default)
#   worker → PROCESS_TYPE=worker
#   beat   → PROCESS_TYPE=beat
ENV PROCESS_TYPE=web

ENTRYPOINT ["bash", "entrypoint.sh"]
