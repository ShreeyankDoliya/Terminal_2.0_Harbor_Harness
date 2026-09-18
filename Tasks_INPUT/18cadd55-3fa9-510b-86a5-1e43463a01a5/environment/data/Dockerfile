FROM python:3.12-slim
WORKDIR /app
RUN mkdir -p bin out etc/hosts.d docs data
COPY bin/audit-tool /app/bin/audit-tool
RUN chmod +x /app/bin/audit-tool
ENV NETWORK_MODE=none
