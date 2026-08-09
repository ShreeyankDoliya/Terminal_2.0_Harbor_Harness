FROM python@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36

WORKDIR /app

COPY src/ /app/src/
COPY tests_project/ /app/tests_project/
COPY tests_empty/ /app/tests_empty/
COPY Makefile pytest.ini /app/

# make is absent from the slim base image and the build graph needs it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends make \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pytest==8.3.3

# Plant the initial broken state as a build step so every reset is byte
# identical, then remove the planter so it is not agent visible.
COPY plant.py /tmp/plant.py
RUN python3 /tmp/plant.py && rm -f /tmp/plant.py

# The cache must appear newer than the specification so the Makefile shortcut
# fires on the first build.
RUN touch -d "2026-01-01T00:00:00Z" /app/src/spec.txt /app/src/generate.py \
 && touch -d "2026-06-01T00:00:00Z" /app/.cache/table.bin

CMD ["/bin/bash"]
