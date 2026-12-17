# syntax=docker/dockerfile:1.12@sha256:93bfd3b68c109427185cd78b4779fc82b484b0b7618e36d0f104d4d801e66d25
FROM 426628337772.dkr.ecr.ap-south-1.amazonaws.com/anubis:python-3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b AS base
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update \
 && apt-get install -y --no-install-recommends util-linux=2.41.5-0+deb13u1 \
 && rm -rf /var/lib/apt/lists/*

FROM base AS build
RUN pip install --no-cache-dir harbor-rewardkit==0.2.1 litellm==1.105.0
# The delivered program runs here on unseen estates, so it gets the same parser as the agent image.
RUN pip install --no-cache-dir pyyaml==6.0.3

FROM base
LABEL org.opencontainers.image.title="0024bce9-2e9b-5b41-bac1-393f51254d9b-tests" \
      org.opencontainers.image.licenses="proprietary" \
      org.opencontainers.image.base.name="426628337772.dkr.ecr.ap-south-1.amazonaws.com/anubis:python-3.12-slim" \
      org.opencontainers.image.base.digest="sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b"
COPY --from=build /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=build /usr/local/bin /usr/local/bin
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
COPY . /tests/
RUN mkdir -p /app
WORKDIR /app
# The image defaults to an unprivileged user. Harbor runs test.sh as root ([verifier].user
# in task.toml): test_output.py runs the delivered program as nobody through setpriv, and
# test.sh locks /tests and /logs/verifier, which only root can do. The default user is not
# nobody, because the verifier kills nobody's processes after each run.
USER 1000:1000
