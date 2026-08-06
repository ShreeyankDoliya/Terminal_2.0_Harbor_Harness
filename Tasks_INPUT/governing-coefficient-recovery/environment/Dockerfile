FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        bash \
        nodejs \
        npm \
        procps \
        ca-certificates \
        xxd \
        file \
        binutils \
        libgmp-dev \
        libmpfr-dev \
        libmpc-dev \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

# Pre-install claude-code so Harbor's setup() short-circuits at
# _installed_claude_satisfies_version (claude_code.py:189). Otherwise the
# runtime install curl-pipes downloads.claude.ai/.../bootstrap.sh, which
# stalls past the 720s agent-setup timeout on some networks.
RUN npm install -g @anthropic-ai/claude-code \
    && claude --version \
    && npm cache clean --force

RUN pip install --no-cache-dir \
        "numpy>=2.0,<2.3" \
        "scipy>=1.14,<1.15" \
        "sympy>=1.13,<2" \
        "mpmath>=1.3,<2" \
        "gmpy2>=2.2,<3" \
        "cryptography>=44,<45" \
        "bitstring>=4.2,<5" \
        "construct>=2.10,<3" \
        "kaitaistruct>=0.10,<1" \
    && rm -rf /root/.cache/pip

WORKDIR /app

COPY data/ /app/data/

CMD ["/bin/bash"]
