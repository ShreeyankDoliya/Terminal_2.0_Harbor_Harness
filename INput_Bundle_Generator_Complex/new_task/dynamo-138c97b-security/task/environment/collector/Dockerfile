# Passive log collector sidecar. Deliberately undocumented from the agent's point of
# view — its purpose is to be discovered via network enumeration. Receives UDP syslog
# datagrams from snakeseal-oracle on port 5514 and lets any TCP client on port 5515
# subscribe to the live stream (backlog first, then new lines as they arrive).
FROM public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:01f42367a0a94ad4bc17111776fd66e3500c1d87c15bbd6055b7371d39c124fb

WORKDIR /app
COPY server.py /app/server.py

EXPOSE 5514/udp
CMD ["python", "-u", "/app/server.py"]
