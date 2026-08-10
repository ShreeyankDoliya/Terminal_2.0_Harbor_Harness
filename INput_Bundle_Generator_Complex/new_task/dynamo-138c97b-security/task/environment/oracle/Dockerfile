# Hidden sidecar image for the SnakeSeal oracle. Agent cannot introspect this Dockerfile
# or the server source because the sidecar is built from ./oracle/ and never mounted or
# COPY'd into the agent container. The agent only sees the network endpoints.
FROM public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:01f42367a0a94ad4bc17111776fd66e3500c1d87c15bbd6055b7371d39c124fb

RUN pip install --no-cache-dir \
        aiohttp==3.10.5 \
        cryptography==43.0.1

WORKDIR /app
COPY server.py /app/server.py

EXPOSE 8080 9090

CMD ["python", "-u", "/app/server.py"]
