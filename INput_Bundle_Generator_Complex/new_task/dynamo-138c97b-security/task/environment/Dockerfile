# Single container image used for BOTH the agent run and the verifier.
# Harbor overlays tests/ at /tests only at verify time, so ground truth stays out of the
# agent's reach — do NOT COPY solution/ or tests/ into this image.
#
# The two sidecar services (snakeseal-oracle, snakeseal-collector) have their own build
# contexts under environment/oracle/ and environment/collector/ and are NOT built from
# this Dockerfile — see environment/docker-compose.yaml.
FROM public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:01f42367a0a94ad4bc17111776fd66e3500c1d87c15bbd6055b7371d39c124fb

# System packages: curl, iputils-ping, dnsutils, netcat-openbsd, and iproute2 are all
# standard network-enumeration tools an agent would reach for while trying to discover any
# hidden sidecar on the container network. Clean apt lists in the same layer.
RUN apt-get update && apt-get install -y --no-install-recommends \
        iproute2 \
        curl \
        iputils-ping \
        dnsutils \
        netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

# Python deps: pytest + pytest-json-ctrf drive the verifier; cryptography and aiohttp are
# the natural libraries for an AES-CTR / async HTTP client exploit; requests kept for
# agents that prefer the sync client.
RUN pip install --no-cache-dir \
        pytest==8.4.1 \
        pytest-json-ctrf==0.3.5 \
        cryptography==43.0.1 \
        aiohttp==3.10.5 \
        requests==2.32.3

WORKDIR /app
