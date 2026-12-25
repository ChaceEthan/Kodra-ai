# Kodra AI - single-container deployment (e.g. Render).
# The Express gateway spawns the Python FastAPI backend itself, so the
# image needs both Node.js and Python (with CPU-only PyTorch).
FROM node:22-bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python dependencies first (better layer caching). CPU-only torch wheel:
# the default PyPI wheel pulls several GB of CUDA libraries.
COPY kodra-core/requirements.txt ./kodra-core/requirements.txt
# --extra-index-url (not --index-url): torch's dependencies such as
# typing-extensions live on PyPI, not on the PyTorch index.
RUN pip3 install --no-cache-dir --break-system-packages \
      --extra-index-url https://download.pytorch.org/whl/cpu torch \
 && pip3 install --no-cache-dir --break-system-packages \
      -r kodra-core/requirements.txt

# Node dependencies + production build (dashboard + bundled gateway).
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

ENV NODE_ENV=production \
    APP_HOST=0.0.0.0

# Render (and most PaaS) inject PORT; the gateway reads APP_PORT or PORT.
CMD ["node", "dist/server.cjs"]
