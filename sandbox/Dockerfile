FROM node:24-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN npm i -g @anthropic-ai/claude-code@2.1.333 @openai/codex@0.172.0 \
    && npm cache clean --force

RUN useradd --create-home --home-dir /home/agent --shell /bin/bash agent \
    && mkdir -p /workspace \
    && chown agent:agent /workspace

ENV DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
WORKDIR /workspace

RUN npm i -g @google/gemini-cli@0.72.0 && npm cache clean --force
COPY --chmod=755 ggskills-gemini /usr/local/bin/ggskills-gemini
COPY gemini-settings.json /usr/local/etc/ggskills/gemini-settings.json
