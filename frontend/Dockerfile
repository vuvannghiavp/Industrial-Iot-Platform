# syntax=docker/dockerfile:1

# Build the Vite application in an isolated, cache-friendly stage.
FROM node:22-alpine AS builder

WORKDIR /app

# Copy dependency manifests first so this layer is reused until dependencies change.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Vite variables are embedded in the static bundle at build time.
# Pass production endpoints in CI, for example:
# --build-arg VITE_API_BASE_URL=https://api.example.com
ARG VITE_API_BASE_URL
ARG VITE_WS_BASE_URL
ARG VITE_WS_PING_INTERVAL_MS
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_WS_BASE_URL=${VITE_WS_BASE_URL} \
    VITE_WS_PING_INTERVAL_MS=${VITE_WS_PING_INTERVAL_MS}

RUN npm run build

# Serve only the compiled static assets in the final, small runtime image.
FROM nginx:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1/health || exit 1

CMD ["nginx", "-g", "daemon off;"]
