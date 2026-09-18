# Bundle: tar-preserve-perms-that-only-triggers-with-p
FROM public.ecr.aws/docker/library/python:3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 -s /bin/bash agent

WORKDIR /app
RUN mkdir -p /app && chown agent:agent /app

COPY --chown=agent:agent data/ /app/

USER agent
