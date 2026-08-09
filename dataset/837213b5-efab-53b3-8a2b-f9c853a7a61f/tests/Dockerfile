FROM python@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
# make is absent from the slim base image and the verifier rebuilds in a sandbox copy.
RUN apt-get update \
 && apt-get install -y --no-install-recommends make \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pytest==8.3.3
WORKDIR /app

# Separate-mode verifiers skip the tests upload, so the image owns /tests itself.
COPY . /tests/
RUN mkdir -p /app
