FROM python:3.12-slim

RUN pip install --no-cache-dir \
        pytest==9.1.1 \
        pytest-json-ctrf==0.5.2

# Separate-mode verifiers skip the tests/ upload, so the image must own /tests/*
# itself. Build context is this directory (tasks/qtm-format-recovery/tests/).
COPY . /tests/

# Pre-create the artifact landing dir; harbor uploads the declared artifact
# (/app/decode.py) and the parent dir must exist.
RUN mkdir -p /app
