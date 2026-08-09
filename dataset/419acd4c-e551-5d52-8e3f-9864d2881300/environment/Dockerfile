FROM python@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY src/ /app/src/
RUN pip install --no-cache-dir pytest==8.3.3 \
 && mkdir -p /app/out /logs/verifier
# Generate the index at build time so every reset is byte identical, then remove
# the generator so the agent cannot read the intended answer out of it.
RUN python3 /app/src/gen_index.py && rm -f /app/src/gen_index.py
CMD ["/bin/bash"]
