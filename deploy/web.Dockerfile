# The web app, built and served by Caddy (M10). Build context: the repo root.
# Stage 1 builds web/ into static files. No API key is needed or available here (.dockerignore drops .env).
FROM node:22-slim AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: Caddy serves the files, asks for the login, and proxies /api (adding X-API-Key) and /classic
FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
