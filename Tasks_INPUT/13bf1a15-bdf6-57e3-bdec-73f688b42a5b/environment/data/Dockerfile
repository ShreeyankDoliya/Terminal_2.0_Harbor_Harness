FROM ubuntu:22.04
RUN apt-get update -qq && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 1000 appuser && useradd -u 1000 -g 1000 -m appuser
WORKDIR /app
COPY bin/reporter /app/bin/reporter
RUN chmod +x /app/bin/reporter
