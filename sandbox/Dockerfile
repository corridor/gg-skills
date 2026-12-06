FROM node:24-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Data and charting libraries, so answers can analyse data and draw charts with no internet access.
RUN pip3 install --no-cache-dir --break-system-packages \
        numpy==2.4.6 pandas==3.1.2 scipy==1.17.1 matplotlib==3.11.2 seaborn==0.13.2 plotly==7.2.0 \
        pillow==13.0.0 openpyxl==3.1.5 python-docx==1.2.0 python-pptx==1.0.2 reportlab==5.1.3 tabulate==0.10.0
ENV MPLBACKEND=Agg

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
