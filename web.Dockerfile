# The web image: Caddy (HTTPS + web server) with the built React app inside. See deploy/Caddyfile.
#
#   docker build -f web.Dockerfile --build-arg SOURCE_COMMIT=$(git rev-parse --short HEAD) -t buildsocial-web .
#
# SOURCE_COMMIT makes the app's "Source code" link point at exactly the code that was built (the AGPL asks
# that users can get the source of the version they use). Left out, the link goes to the repository.

# ---------------------------------------------------------------- 1. Build the frontend
FROM node:22-alpine AS build
WORKDIR /frontend
# Packages first (cached until package-lock.json changes). npm ci: exactly what the lock file says.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG SOURCE_COMMIT=""
ENV VITE_SOURCE_COMMIT=$SOURCE_COMMIT
RUN npm run build

# ---------------------------------------------------------------- 2. Caddy with the built files
FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /frontend/dist /srv
