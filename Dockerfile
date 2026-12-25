# Python app + Node (for the Claude Code CLI used by Anthropic:Backend="cli").
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm ca-certificates \
    && npm install -g @anthropic-ai/claude-code \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY transfer_agent ./transfer_agent
COPY data ./data

# run as a normal user; the CLI keeps its state under $HOME
RUN useradd -m app && mkdir -p /app/storage && chown -R app /app
USER app

CMD ["python", "-m", "transfer_agent"]
