# The single container image for both agent and verifier (canonical TB2).
# Verifier deps and IANA tzdata are baked here so test.sh installs nothing at verify time.
FROM public.ecr.aws/docker/library/ubuntu:24.04@sha256:0d39fcc8335d6d74d5502f6df2d30119ff4790ebbb60b364818d5112d9e3e932

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        tzdata \
    && pip install --no-cache-dir --break-system-packages \
        pytest==8.4.1 \
        pytest-json-ctrf==0.3.5 \
        tzdata==2024.2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Broken scheduler module (the artifact the agent edits) and three public examples.
COPY data/scheduler.py /app/scheduler.py
COPY data/examples /app/examples

# Full contract for the next_run callable lives at /app/DESIGN.md.
COPY data/DESIGN.md /app/DESIGN.md

# US and JP holiday calendars ship in the image. The other regions named by fixtures
# (BR, GB, AU, IN, ZA, DE) are held out and only available to the verifier at /tests/holidays.
COPY data/holidays /app/holidays
