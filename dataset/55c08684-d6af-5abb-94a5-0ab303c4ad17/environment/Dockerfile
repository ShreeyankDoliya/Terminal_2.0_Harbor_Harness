FROM python@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36

WORKDIR /app

COPY src/ /app/src/

RUN pip install --no-cache-dir pytest==8.3.3

# Generate the logs at build time so every reset is byte identical, then remove
# the generator so the agent cannot read the offsets or the cut point from it.
RUN python3 /app/src/gen_logs.py && rm -f /app/src/gen_logs.py

RUN mkdir -p /app/out

CMD ["/bin/bash"]
