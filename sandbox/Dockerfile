FROM node:24-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages pytest==9.2.0

RUN useradd --create-home --home-dir /home/agent --shell /bin/bash agent \
    && mkdir -p /workspace \
    && chown agent:agent /workspace

WORKDIR /workspace
