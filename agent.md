# Workspace Instructions: BuildSocial

## 1. Context
- Read `docs/ARCHITECTURE_AND_ROADMAP.md` before proposing changes or creating modules.
- BuildSocial is meant to be a real product: a multi-agent suite that researches, plans and writes social media content with human approval.
- **Current phase: agent + harness only**, run from the CLI. No web API, database, frontend or Docker yet.

## 2. Architectural boundaries
- `buildsocial/harness/` is generic and must not contain social-media logic. `buildsocial/agents/` and `buildsocial/tools/` hold the domain code.
- Agents and the harness never import a provider SDK; they use `buildsocial/harness/llm/types.py` and the `LLMClient` interface. Provider-specific code lives only in adapters.
- Model names, endpoints, prices and per-agent model choice live in `models.yaml`; API keys live in `.env`. Never hardcode either.
- Agents exchange typed Pydantic models through the pipeline; they never talk to each other directly.
- Use deterministic Python for exact work and LLMs for reasoning and generation.

## 3. Collaboration style
- **Plan before building.** Don't write code until the user approves the step.
- **One step at a time.** Before writing each file, explain why it exists, how it fits in, and the tradeoffs. Verify each step runs before moving on.
- **Minimal dependencies.** Add a dependency only when a step needs it, and say why.
- **Cost-conscious.** Track tokens and cost per run from early on.

## 4. Current status
- Done: Step 0 (repo structure cleaned), Step 1 (LLM layer + real Sarvam call working).
- Done: Step 2 (Content agent via CLI, platform rules in code, cost reporting, reasoning off by default).
- Done: Step 2f (skills files per platform and format, loaded by code from the brief).
- Done: Step 3 (tracing to `traces/`, viewer: `uv run buildsocial trace`).
- Done: Gemini adapter (`harness/llm/gemini.py`, Interactions API, Google Search built in); research model chosen in models.yaml.
- Done: Two-layer research (shared market + private topic) with caching in `research_cache/`.
- Done: Strategy, Content, Reviewer (+1 automatic revision), human approval loop, posts saved to `output/`.
- Done: Product facts in brand profiles; findings tagged by scope; `buildsocial spend` for recorded cost.
- Models: research `gemini-3.5-flash-lite` (paid, small credit: only on cache miss); strategy/content `sarvam-105b`
  (20s timeout: about half its calls hang, retries answer fast); reviewer `deepseekv4.1-flash-1017` via Sarvam.
- Test brands (local fixtures only): `examples/brew-house.yaml` (fictional), `mamaearth.yaml`, `zerodha.yaml`.
- Done: evals (`buildsocial eval`, `eval-compare`): 6 cases, frozen research, code checks + DeepSeek judge.
  Results 2026-11-18: baseline 3/6 -> 6/6 after product facts + must-name-product check (repeat run also 6/6).
  Average scores move ~0.3 between identical runs: don't trust smaller differences from a single run.
  2 revision rounds: fewer open issues (13 -> 7) but worse safety (3/6); default stays 1 (`--max-revisions`).
- Done: fallback model (sarvam-105b -> deepseekv4.1-flash-1017 on transient failures).
- Done: storage layer (`harness/storage.py`): ALL runtime data (traces, research cache, posts, eval results)
  goes through Storage: local (default) or a GCS bucket (`BUILDSOCIAL_STORAGE=gcs`). Project files stay files.
- Done: runtime data on GCS bucket `gs://build-social` (BUILDSOCIAL_STORAGE=gcs; key as one-line GCS_CREDENTIALS_JSON
  in .env, service account with Storage Object Admin on that bucket only). Local research cache, posts and eval
  results copied up; old local traces still only on the laptop.
- API phase (branch `sg/api`): Step 1 done: Postgres in Docker (`docker compose up -d`, 127.0.0.1 only),
  tables organizations/brands/runs/posts (`buildsocial/db/models.py`), Alembic migrations in `migrations/`
  (`uv run alembic upgrade head`). DATABASE_URL in .env; only it changes for Cloud SQL later.
  Step 2 done: FastAPI app (`buildsocial/api/`), GET /health, brand CRUD at /brands (body = BrandProfile),
  `buildsocial api` (http://127.0.0.1:8000/docs), `buildsocial import-brands examples/*.yaml`.
  (Sign-in came later: Google sign-in, a workspace per user, a ₹10 spending limit; see auth.py, db/spend.py.)
  API tests use in-memory SQLite (tests/conftest.py); they sign in as an admin in the default workspace.
  Step 3 done: POST /brands/{id}/runs (202, queued), GET /runs/{id} (live progress), GET /runs;
  `buildsocial worker` claims runs with SELECT ... FOR UPDATE SKIP LOCKED, runs the pipeline with an
  on_progress callback, saves the post (status pending) or the error; stuck runs failed on restart.
  Verified end to end on Postgres + real models (~16s, ~INR 0.14).
  Step 4 done: review queue at /posts (list, get with full_text, approve, reject, revise -> revision run that
  updates the SAME post, old draft in history). Verified end to end on Postgres + real models.
  Found: revision feedback is only partly applied (asked <400 chars, got 633) and nothing checks it.
  Next: Step 5 (wrap-up: README for running API + worker, push/PR), then quality work.
- Frontend phase (branch `sg/frontend`): F1 done: React + Vite + TypeScript in `frontend/`, React Router,
  TanStack Query, types generated from the API (`npm run gen:api`), dev proxy /api -> :8000, sidebar layout +
  API status dot, placeholder pages. Plain CSS. WSL has only 3.8 GB RAM (builds can be killed when tight).
  F2-F5 done: review queue (filters in URL), post detail (flagged phrases highlighted, issues, plan, facts
  with sources, earlier drafts), approve / reject / revise with live progress, new post -> /runs/{id} live
  progress -> post, brands list + profile. Next: push sg/frontend + PR; then quality work.
- Chat phase (branch `sg/chat`, from sg/frontend): plan = router agent (DeepSeek via Sarvam) choosing from fixed
  actions (create/revise/approve/reject post, answer about a post, clarify) and READ-ONLY data tools (count/list
  posts, run stats, spend, brand info; analytics later). Never model-written SQL; answers phrased only from tool
  results. C1 done: conversations + messages tables (migration 873eef5502ca), /conversations endpoints.
  C2 done: chat agent (agents/chat.py, DeepSeek; picks one action, check() rejects what can't be
  done) + executor (buildsocial/chat.py, same db functions as the buttons) + POST
  /conversations/{id}/messages (returns user + assistant message; run/post cards as attachments).
  Live check: ~1 s/reply, ~INR 0.008/message.
  C3 done: `lookup` action -> read-only data tools in buildsocial/chat_data.py (count_posts,
  list_posts, run_stats, spend from runs.cost, brand_info; org-scoped, no model-written SQL) ->
  DataAnswerAgent writes the reply from the result; check() rejects numbers not in the data;
  fallback shows the data card. Lookup fields are flat (nested `query` object was skipped by
  DeepSeek). Live: 5 questions, all correct first try, INR 0.05.
  C4 done: chat is the home page (frontend/src/pages/Chat.tsx): / = new chat (conversation created on
  the first message), /chat/:id, chat list in the sidebar, brand picker, run/post/data/error cards
  (components/ChatCards.tsx; run cards poll and turn into the post with Approve/Revise/Reject).
  Review queue moved to /queue.
  C5 done: post_number lets the chat act on a post from the last list ("approve the second one";
  "open here" button sends "Show me post N"); DELETE /conversations/{id} (posts kept); rename and
  delete in the chat header; titles cut at a word boundary (50 chars).
  Brand form done: /brands/new and /brands/:id/edit (frontend/src/pages/BrandForm.tsx) on the existing
  POST/PUT /brands. Single-org demo for now; login + per-org visibility later (see roadmap).
- Adding a platform or format: add it to `schemas.py`, add its skill file, and (platforms) its limits in `PLATFORM_RULES`; a test fails if any is missing.
- Open: research facts can be safe but thin (strategy picks few facts); reviewer sometimes over-flags; Sarvam hangs.
- Redesign D (branch sg/redesign): frontend follows the user's Canva design ("BuildSocial" + "BuildSocial – App
  screens"). Tokens #f8fbf8 / #3e4044 / #e3dfd6 / #8e99a2, split-circle logo, collapsible sidebar (New chat,
  Pipelines, Scheduled, Reviews, Brands, Recents), pill composer with + menu (brand, platform). Fonts in the design
  are Canva Sans Bold + TT Rounds Neue (not free for web): stand-ins Figtree + Nunito via --font-heading/--font-body.
  Pipelines page (CI-style step chains, lib/steps.ts) + pipeline detail, built on GET /runs (no backend change).
  Scheduled page explains the coming feature (no fake data). Review queue -> /reviews. Next: P backend (run trigger,
  planned steps), then quality Q1-Q2, then schedules S1-S3.
- P done (branch sg/pipelines): runs.trigger (chat / form / schedule; NULL for older runs) + runs.conversation_id
  (FK, ON DELETE SET NULL), migration 379e721dc043. Chat sets chat + conversation; New post form and Revise
  button set form. RunOut exposes both; Pipelines shows "New post from chat “title”" etc., detail links to the chat.
  Next: quality Q1-Q2, then schedules S1-S3.
- Q1 done (branch sg/quality): revision evals. `buildsocial eval-revisions [--make-starts]`, cases in
  evals/revision_cases.yaml, fixed starting posts in evals/revision_starts/. Measurable requests are checked by
  code (buildsocial/feedback_rules.py); others by FeedbackCheckAgent (DeepSeek, must quote evidence).
  Baseline 2026-11-26: 3/7 cases pass, 6/9 requests done, 1 broke (judge flagged "we built Coin"; maybe strict).
  Misses: under-400 -> 455 chars; "friendlier" only slightly; "end with a question" -> question then a CTA.
  Cost: starts + baseline INR 0.75. Next: Q2 (check feedback after revising, one retry, show ✓/✗ on the post).
- Q2 done: revise_with_feedback now checks the feedback (FeedbackCheckAgent splits it into requests; measurable
  ones decided by code), retries ONCE if anything was missed with the measured requests as hard rules in
  ContentAgent.check (exact errors, e.g. "cut at least 149 characters"); if the writer still can't comply the
  first revision is kept and shown honestly. Checks are stored on the post's revise note ("checks") and shown as
  "Your requests ✓/✗" on the post page and the chat card; Pipelines shows a "Check" step.
  Revision evals (7 cases): baseline 3/7 pass, 6/9 requests -> check+retry 4/7, 7/9 -> hard rules 4/7, 8/9
  (measurable requests 5/7 -> 7/7). Remaining failures: tone requests vary run to run ("friendlier"), and the
  judge flags writer claims ("aapko zaroor pasand aayega", Coin wording): that's Q3 (reviewer/judge strictness,
  promised results). Spend today ~INR 2.1 (all DeepSeek/Sarvam, no Gemini).
- Q3 done (branch sg/reviewer): reviewer evals on hand-labelled posts (`buildsocial eval-reviewer`,
  evals/review_cases.yaml: 4 clean + 9 with 12 planted problems; also scores the eval judge).
  Fixed-data baseline: caught 12/12, false alarms 7, clean posts flagged 2/4 -> final: 12/12, 2, 0/4.
  Changes: off_plan only for losing the topic/product or contradicting the key message (CTA wording / angle
  nitpicks -> new non-blocking Review.suggestions, shown greyed on the post page); one shared PRODUCTS_HEADING for
  writer/strategist/reviewer/judge ("what a product IS may come from the description"; fixes the Coin false alarm).
  Generation eval vs 2026-11-18: 6/6 pass, open review issues 13 -> 4, invented/promised still 0, voice 4.0 -> 4.17,
  usefulness 3.83 -> 3.5 (within noise ~0.3). Judge still misses "FLAT 50% OFF" (1/8). Spend Q1-Q3: INR 4.54.

