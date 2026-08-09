#!/bin/bash
# The service is started by the image entrypoint and runs as root. This helper
# only waits for the socket, so a client can call it without needing privileges.
for _ in $(seq 1 50); do [ -S /app/run/svc.sock ] && exit 0; sleep 0.1; done
echo "wire service did not come up" >&2
exit 1
