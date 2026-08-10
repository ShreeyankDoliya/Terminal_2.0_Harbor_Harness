# The single container image — built for BOTH the agent run and the verifier (canonical
# TB2: one image, no separate verifier build stage). The verifier's Python deps (pytest)
# are baked here at build time so nothing is installed at verify time. The oracle and the
# grading code are never copied into this image; Harbor overlays the grading tree at
# verify time only, so the ground-truth key stays out of the agent's reach.
FROM public.ecr.aws/docker/library/ubuntu:24.04@sha256:0d39fcc8335d6d74d5502f6df2d30119ff4790ebbb60b364818d5112d9e3e932

# Deps baked at BUILD time so nothing is installed at verify time. pytest runs the
# verifier; python3-fpylll (the distro lattice-reduction library, pinned by the base image
# digest) is the standard tooling a solver uses for the signature analysis and is provided
# in the environment so the task is about the cryptanalysis, not fighting a package build.
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip python3-fpylll \
    && pip install --no-cache-dir --break-system-packages pytest==8.4.1 pytest-json-ctrf==0.3.5 \
    && rm -rf /var/lib/apt/lists/*

# Challenge inputs (ledger, keyring, reference SDK + spec). No secrets or ground truth here.
RUN mkdir -p /app
COPY data /app

WORKDIR /app
