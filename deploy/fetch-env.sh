#!/usr/bin/env bash
# Downloads the production settings from Secret Manager into .env.production (next to docker-compose.prod.yml).
# Run on the server, in /opt/buildsocial, before starting or restarting the app:
#
#   deploy/fetch-env.sh && docker compose -f docker-compose.prod.yml --env-file .env.production up -d
#
# The server reads the secret as its own identity (buildsocial-server), which may read this one secret only.
# To change a setting: add a new version of the secret in the console (Secret Manager -> buildsocial-env ->
# New version), then run the command above. Never edit .env.production on the server: the next fetch replaces it.
# POSTGRES_PASSWORD is the exception: the database keeps the password it first started with, so changing it
# needs a planned rotation (change it inside Postgres too), not just a new secret version.
set -euo pipefail

SECRET="${BUILDSOCIAL_SECRET:-buildsocial-env}"
VERSION="${1:-latest}" # or a version number, to go back to earlier settings
PROJECT="$(curl -fsS -H 'Metadata-Flavor: Google' \
  http://metadata.google.internal/computeMetadata/v1/project/project-id)"

umask 077 # the file is created readable by its owner only
tmp="$(mktemp .env.production.XXXXXX)"
trap 'rm -f "$tmp"' EXIT

gcloud secrets versions access "$VERSION" --secret="$SECRET" --project="$PROJECT" --quiet > "$tmp"
# Refuse an empty or obviously wrong download instead of breaking the running site's settings.
grep -q '^POSTGRES_PASSWORD=.' "$tmp" || { echo "fetch-env: the secret has no POSTGRES_PASSWORD; not replacing .env.production" >&2; exit 1; }

mv "$tmp" .env.production
trap - EXIT
echo "fetch-env: .env.production updated from $SECRET ($VERSION), $(grep -c '^[A-Z_]*=' .env.production) settings"
