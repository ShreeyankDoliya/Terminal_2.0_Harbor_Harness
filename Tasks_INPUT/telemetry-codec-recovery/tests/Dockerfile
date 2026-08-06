FROM python:3.12-slim

RUN pip install --no-cache-dir \
        pytest==9.1.1 \
        pytest-json-ctrf==0.5.2

# Separate-mode verifiers skip the tests/ upload, so the image must own /tests/*
# itself. Build context is this directory (tasks/telemetry-codec-recovery/tests/).
COPY . /tests/

# Pre-create the artifact landing dir; harbor uploads the declared artifacts
# (/app/decode.py and /app/encode.py) and the parent dir must exist.
RUN mkdir -p /app
