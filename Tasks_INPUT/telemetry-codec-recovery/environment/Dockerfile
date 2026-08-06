FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        xxd \
        file \
        curl \
        bash \
        nodejs \
        npm \
        procps \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Pre-install claude-code so Harbor's setup() short-circuits at
# _installed_claude_satisfies_version (claude_code.py:189). Otherwise the
# runtime install curl-pipes downloads.claude.ai/.../bootstrap.sh, which
# stalls past the 720s agent-setup timeout on some networks.
RUN npm install -g @anthropic-ai/claude-code \
    && claude --version \
    && npm cache clean --force

WORKDIR /app

COPY data /app/data
