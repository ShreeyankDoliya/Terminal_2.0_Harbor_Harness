FROM python@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36

WORKDIR /app

COPY src/ /app/src/
COPY records.json /app/records.json
COPY start.sh /usr/local/bin/start-service

RUN chmod +x /usr/local/bin/start-service \
 && pip install --no-cache-dir pytest==8.3.3 \
 && useradd -m -u 1000 agent \
 && mkdir -p /app/out /app/run /logs/verifier \
 && chown -R agent:agent /logs \
 && chown -R agent:agent /app \
 # The durable store and the commit journal belong to the service alone. They
 # live in a root owned directory so the agent can read them but cannot write
 # them, which is what makes the journal evidence rather than a claim.
 && chown root:root /app/run && chmod 755 /app/run

# The service starts as root before the shell drops to the agent user, so it
# retains write access to its own state directory.
ENTRYPOINT ["/bin/bash", "-c", "python3 /app/src/server.py >/app/run/service.log 2>&1 & \
for _ in $(seq 1 50); do [ -S /app/run/svc.sock ] && break; sleep 0.1; done; \
exec setpriv --reuid=1000 --regid=1000 --init-groups \"$@\"", "--"]

CMD ["/bin/bash"]
