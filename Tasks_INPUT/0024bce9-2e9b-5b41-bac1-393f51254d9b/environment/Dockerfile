# syntax=docker/dockerfile:1.12@sha256:93bfd3b68c109427185cd78b4779fc82b484b0b7618e36d0f104d4d801e66d25
# Bundle: 0024bce9-2e9b-5b41-bac1-393f51254d9b
FROM ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb AS uv

FROM 426628337772.dkr.ecr.ap-south-1.amazonaws.com/anubis:python-3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b AS base
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN groupadd -g 1000 agent && useradd -u 1000 -g 1000 -m -d /home/agent -s /bin/bash agent
ENV HOME=/home/agent
RUN apt-get update && apt-get install -y --no-install-recommends curl=8.14.1-2+deb13u7 ca-certificates=20250419+deb13u1 tmux=3.5a-3 bash=5.2.37-2+b10 procps=2:4.0.4-9 file=1:5.46-5 && rm -rf /var/lib/apt/lists/*
# YAML parser for the profile registers (the agent runtime is offline).
RUN pip install --no-cache-dir pyyaml==6.0.3

FROM base AS build
COPY --from=uv /uv /uvx /bin/

# Pre-baked agent runtime so a sealed (no-network) run can start the agent.
RUN uv venv /opt/openhands-sdk-venv --python /usr/local/bin/python3.12 --clear \
    && . /opt/openhands-sdk-venv/bin/activate \
    && uv pip install openhands-sdk==1.55.1 openhands-tools==1.55.1 cyclopts==5.7.0 posthog==8.11.0 wcwidth==0.9.5 litellm==1.105.0 fastapi==0.165.0 \
    && /opt/openhands-sdk-venv/bin/python -c "import openhands.sdk, openhands.tools" \
    && chmod -R a+rX /opt/openhands-sdk-venv

FROM base
LABEL org.opencontainers.image.title="0024bce9-2e9b-5b41-bac1-393f51254d9b" \
      org.opencontainers.image.licenses="proprietary" \
      org.opencontainers.image.base.name="426628337772.dkr.ecr.ap-south-1.amazonaws.com/anubis:python-3.12-slim" \
      org.opencontainers.image.base.digest="sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b"
COPY --from=build /opt/openhands-sdk-venv /opt/openhands-sdk-venv

RUN mkdir -p /app/out && chown -R 1000:1000 /app
WORKDIR /app
COPY data /app/data
COPY docs /app/docs
# The image runs as the unprivileged agent user, the same user as [agent].user in task.toml.
USER 1000:1000
CMD ["sleep", "infinity"]
