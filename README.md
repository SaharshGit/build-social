# BuildSocial

AI agents that research, plan, write and review social media posts for a brand, with a person approving every post before it's used.

```
brand + brief
  ─► research (web search: shared market research + private topic research, cached)
  ─► strategy (one angle, a key message, which researched facts to use)
  ─► content  (platform-native post; platform rules checked in code)
  ─► reviewer (brand rules, invented claims, promised results) ─► one automatic revision
  ─► review queue: a person approves, rejects, or asks for a revision
```

It runs as a **web API** (FastAPI) with a **background worker**, a **Postgres** database, and a **Google Cloud Storage** bucket (or local folders) for traces and cached research. The same pipeline also runs from the command line.

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker (Docker Desktop with WSL integration on Windows).

```bash
uv sync                      # install dependencies
uv run playwright install --only-shell chromium   # headless browser that renders post images (~280 MB, once)
cp .env.example .env         # then fill in the values (see below)
docker compose up -d         # start Postgres (127.0.0.1:5432, data kept in a Docker volume)
uv run alembic upgrade head  # create / update the database tables
uv run buildsocial import-brands examples/*.yaml   # load the example brands
```

`.env` (never committed) holds:

| Variable | What |
|---|---|
| `SARVAM_API_KEY` | strategy, content and reviewer models (Sarvam; the reviewer is DeepSeek served by Sarvam) |
| `GEMINI_API_KEY` | research (Gemini with Google Search) |
| `POSTGRES_PASSWORD`, `DATABASE_URL` | the local database; only `DATABASE_URL` changes for a cloud database |
| `BUILDSOCIAL_STORAGE` | `local` (folders in this project) or `gcs` (a bucket) for traces, research cache and saved files |
| `BUILDSOCIAL_GCS_BUCKET`, `GCS_CREDENTIALS_JSON` | for `gcs`: the bucket name and a service-account key (one line) with access to that bucket only |

Which model each agent uses, with prices, is set in [`models.yaml`](models.yaml).

## Run the API

Two processes, in two terminals:

```bash
uv run buildsocial api       # the web API (its docs: see below)
uv run buildsocial worker    # does the slow work: processes queued runs
```

Then, on the API docs page (or with any HTTP client): sign in to the app as an admin, then open
http://localhost:5173/api/docs. The docs and `/openapi.json` are for admins only.

1. `GET /brands`: pick a brand id
2. `POST /brands/{brand_id}/runs` with `{"topic": "...", "platform": "instagram"}`: returns a run id immediately (status `queued`)
3. `GET /runs/{run_id}`: watch `current_step` and `steps` until `status` is `done`; it then has a `post_id`
4. `GET /posts?status=pending`: the review queue; `GET /posts/{post_id}` shows the post, its open review issues, its plan, and the facts it used with their sources
5. `POST /posts/{post_id}/approve`, `/reject`, or `/revise` with `{"feedback": "..."}` (a revision updates the same post; earlier drafts stay in its history)

Everything except `/health` and `/auth/*` needs sign-in: sign in with Google in the app first (the session
cookie then works for these requests too). Set `GOOGLE_CLIENT_ID` and `BUILDSOCIAL_ADMIN_EMAILS` in `.env` (see
`.env.example`). Anyone with a Google account may sign in, unless `BUILDSOCIAL_ALLOWED_EMAILS` lists who may.
Each person works in their own workspace, and their AI use stops at ₹10 (`BUILDSOCIAL_SPEND_LIMIT_INR`);
everyone's together stops at ₹500 (`BUILDSOCIAL_TOTAL_LIMIT_INR`). Admins have no limit and can block people on
the Users page. The first admin to sign in takes over the workspace from before sign-in existed. The command line still works in that workspace.

## Command line

```bash
uv run buildsocial run --brand examples/mamaearth.yaml --topic "onion hair oil for winter hair care" --platform instagram
uv run buildsocial research ...     # research only
uv run buildsocial trace            # what happened in the last run (prompts, replies, cost)
uv run buildsocial spend            # recorded LLM cost per model
uv run buildsocial eval --label my-change          # score 6 fixed cases (frozen research)
uv run buildsocial eval-images --label my-change   # score the image step: 8 fixed cases, images + contact sheet
uv run buildsocial eval-compare <a.json> <b.json>  # compare two eval runs (posts or images)
```

## Tests

```bash
uv run pytest
```

All tests use fake models and a throwaway in-memory database: no API keys, no Docker, no cost.

## Costs

A typical run costs about ₹0.12–0.19 of Sarvam credit. Research calls Gemini only when it isn't cached: market research is shared per industry and market for a week, topic research is cached per brand for 7 days. `buildsocial spend` shows the recorded totals.

## Deploying

Production runs as five Docker containers on one server, described in `docker-compose.prod.yml`:

| Container | What it does |
|---|---|
| `caddy` | the only one reachable from outside (ports 80/443): HTTPS (automatic certificates), the React app, and `/api/...` passed on to the API |
| `api` | the FastAPI app |
| `worker` | runs queued pipelines and due schedules |
| `postgres` | the database (not reachable from outside) |
| `migrate` | updates the database tables at each start, then exits |

The images: `Dockerfile` (API, worker and migrations, with Chromium for the image renderer; runs as a non-root
user) and `web.Dockerfile` (Caddy with the built frontend, config in `deploy/Caddyfile`). Neither contains any
settings or secrets: those come from `.env.production` when the containers start.

**Try it on your laptop** (https://localhost; the browser will warn about Caddy's local certificate):

```bash
cp .env.production.example .env.production     # fill it in; BUILDSOCIAL_DOMAIN=localhost, BUILDSOCIAL_STORAGE=local
chmod 600 .env.production
SOURCE_COMMIT=$(git rev-parse --short HEAD) docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.production ps      # all running, migrate "Exited (0)"
docker compose -f docker-compose.prod.yml --env-file .env.production down    # stop (data is kept in Docker volumes)
```

It is a separate project (`buildsocial-prod`) from the development database in `docker-compose.yml`, so the two
never touch each other. Google sign-in only works on origins listed in the OAuth client, so add
`https://localhost` there to sign in on the trial.

**On the server**, the same command with `BUILDSOCIAL_DOMAIN` set to the real domain (its DNS A record pointing at
the server, ports 80 and 443 open) and `BUILDSOCIAL_STORAGE=gcs`. Add the domain to the OAuth client's authorised
JavaScript origins. To update: `git pull`, then the same `up -d --build`; `migrate` updates the tables first.

**Backups**: `deploy/backup.sh` dumps the database, checks the dump can be read, and uploads it to
`gs://$BUILDSOCIAL_BACKUP_BUCKET/backups/`. Run it nightly from cron, and let the bucket delete dumps after 14 days
(`deploy/backup-lifecycle.json`); both commands, and how to restore, are at the top of the script.
`deploy/backup.sh ./backups` writes to a local folder instead.

**Logs**: `docker compose -f docker-compose.prod.yml --env-file .env.production logs -f api worker` (each
container keeps at most 30 MB).

## Project layout

```
buildsocial/
├── harness/     generic agent harness: LLM adapters (Sarvam, Gemini, fallback), agent loop, tracing, storage, skills
├── agents/      research, strategy, content, reviewer, judge (+ prompts/)
├── skills/      per-platform and per-format writing guidance
├── pipeline.py  the agents in order
├── api/         FastAPI app and routes
├── db/          database tables and operations
├── worker.py    background worker
└── cli.py       the `buildsocial` command
migrations/      database schema changes (Alembic)
deploy/          production: Caddy config, database backup script
examples/        test brand profiles (local test data, see below)
evals/           eval cases, frozen research, test photos (evals/photos)
docs/            architecture and roadmap
```

## Notes

- `examples/mamaearth.yaml` and `examples/zerodha.yaml` are local test files built from public information. They aren't affiliated with those companies, and generated posts must not be published. `brew-house.yaml` is fictional.
- Never commit `.env` or service-account keys. `traces/`, `research_cache/`, `output/`, `evals/results/` and `evals/local/` are git-ignored.

See [docs/ARCHITECTURE_AND_ROADMAP.md](docs/ARCHITECTURE_AND_ROADMAP.md) for the design and what's next.

## Licence

BuildSocial is free software under the [GNU Affero General Public License v3.0 or later](LICENSE)
(`AGPL-3.0-or-later`). You may use, change and share it; if you run a changed version as a service for
others, you must offer them its source code under the same licence.

Copyright (C) 2026 Saharsh
