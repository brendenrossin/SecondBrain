---
slug: second-brain
description: 'Local-first semantic memory over the Obsidian vault: hybrid search (BM25
  + vectors), LLM rerank + synthesis, Next.js Mission Control UI, daily sync.'
specs_dir: docs/specs
test_cmd: uv run python -m pytest -q
created: '2026-11-21'
---
# Project context

<!-- The living brief for this repo. witt_brief shows this every session — keep it short and current.
     Update "Current state" in the `close` skill. -->

## What it is
SecondBrain is Brent's personal semantic memory over the Obsidian vault at
`~/Obsidian-Vault/main-vault`. It indexes the vault's notes and answers questions with citations
using hybrid retrieval (BM25 + vectors), an LLM rerank and grounded synthesis. It also runs task
aggregation, a daily briefing and digest, and an RSS feed (FEED-1). It is local-first and
suggestion-only, and the vault is the single source of truth.

## Stack & conventions
- Python 3 + FastAPI (`src/secondbrain/`), managed with `uv`. **Always `uv run python -m pytest`**:
  plain `uv run pytest` resolves to Anaconda's pytest.
- Frontend: Next.js 15 in `frontend/`, served as a production build (`npm run start`). Gradio
  (`secondbrain.ui`) is deprecated.
- `test_cmd` = the full suite: 1904 tests in about 55s (2026-11-29, after spec 010). It's
  still fine for the synchronous Implemented gate. Frontend tests: `cd frontend && npx vitest run`
  (vitest 5 + jsdom + RTL, added by spec 006).
  `make check` = ruff + mypy + pytest.
- Recall dataset checks (spec 004, ADR-006): pytest checks `recall_queries.yaml` structurally, and
  live-vault drift only raises a `RecallDatasetDriftWarning`. The recall eval is the hard gate. Don't
  quote a null query's `must_not_appear` term in a Witt note, or the eval fails on "null
  contamination". Don't add `filterwarnings = ["error"]`.
- Settings come from `config.py` (pydantic-settings, `SECONDBRAIN_` prefix, `.env` at the repo root).
- LLMs: Anthropic `claude-haiku-4-5` by default for rerank and answers, with an OpenAI option and a
  local Ollama option (`gemma4:26b-a4b-it-qat` for both rerank and synthesis, `reasoning_effort: "none"`).
- Embeddings: local `BAAI/bge-base-en-v1.5` (`SECONDBRAIN_EMBEDDING_PROVIDER=local`).
- Repo process docs live in `docs/ROADMAP.md`, `docs/DELIVERED.md` and `docs/features/*.md` (pre-Witt).
  New non-trivial work starts as a Witt spec in `docs/specs/`.

## Architecture in brief
**launchd services** (`~/Library/LaunchAgents/`):

| Label | What it runs | Notes |
|---|---|---|
| `com.secondbrain.api` | `caffeinate -ims uv run uvicorn secondbrain.main:app` on **127.0.0.1:8000** | KeepAlive. `caffeinate` stops the Mac Studio sleeping so Tailscale stays up. Health: `GET /health`. Routes under `/api/v1`. Env `HF_HUB_OFFLINE=1` (spec 001): the cached embedder loads with no hub call. Unset it temporarily when changing embedders. |
| `com.secondbrain.ui` | `npm run start` in `frontend/` on **127.0.0.1:7860** | Next.js prod build. After frontend edits: `npm run build`, then restart. |
| `com.secondbrain.daily-sync` | `uv run python -m secondbrain.scripts.daily_sync all` every 3600s | inbox → tasks → projects → index → extract → weekly → feed. Feed runs last and swallows its own errors. |
| `com.secondbrain.langfuse` | `etc/langfuse/start.sh`: starts Docker Desktop if needed → `compose up -d --wait` → waits for :3000 health → kickstarts the API | KeepAlive `SuccessfulExit=false` (retries failures every 60s, stays down after success). Optional trace viewer. Logs to `data/langfuse.log`. Spec 002. |

**Data** (`data/`, gitignored):
- ChromaDB `PersistentClient` at `data/chroma/`, collection `chunks`.
- SQLite (WAL): `lexical.db` (FTS5), `index_tracker.db`, `index_cache.db`, `conversations.db`,
  `metadata.db`, `usage.db`, `feed.db`.
- OTel spans are written as JSONL to `data/traces/YYYY-MM-DD.jsonl`.
- Logs go to `data/logs/` and are rotated by `etc/newsyslog.d/secondbrain.conf`.
- `data/recall_log.jsonl`: one line per served recall (200 or 503), rotated by the same conf.
- `data/eval/recall-*.json`: recall eval reports.

**Recall (spec 001):** `secondbrain-mcp` (`src/secondbrain/mcp_server.py`, console script in
`.venv/bin/`) is a stdio MCP server with one typed `recall` tool. It's a thin httpx client over
`POST /api/v1/recall` (`api/recall.py`) and never opens the stores. The base URL comes from `.env`
host/port, which must match the plist. Recall is retrieval-only, over `Witt/` notes:
- hybrid search with no rerank and no LLM
- a fixed sanity floor, `SECONDBRAIN_RECALL_MIN_SIMILARITY` (default 0.40, min 0.3)
- requires `embedding_provider=local`, else 503
- zero spans
- its own per-request read-only `lexical.db` connection

`SECONDBRAIN_EMBEDDER_WARMUP=true` loads the model at API startup. Kind and project come from the
Witt path layout (`vault/witt.py`). Quality is checked by `uv run python -m secondbrain.eval.recall_eval`
against the live API.

**API guards (ADR-016, 2026-11-29):** `TrustedHostMiddleware` allows only `settings.trusted_hosts`
(`127.0.0.1`, `localhost`); the Next proxy rewrites Host to 127.0.0.1:8000. Tests add `testserver`
via `SECONDBRAIN_TRUSTED_HOSTS` in `tests/conftest.py`, so a client on `http://test` gets 400. Feed
write routes use `reject_cross_site` (`api/feed.py`): `Sec-Fetch-Site`, else `Origin` ∈
`settings.ui_origins`. Reuse it for any new state-changing route.

**KLIB-1 fetcher (`ingestion/fetcher.py`, spec 009):** every fetch and redirect hop goes through
`check_public_url` (all resolved addresses must be public). Bodies are streamed with caps (5 MB
pages/subtitles, 10 MB PDFs) and a 90 s deadline, and only one gzip/deflate encoding layer is
accepted. yt-dlp is pinned to its YouTube extractor. ESPN answers with an empty 202, so ESPN saves
fail with a readable error.

**Ingestion:**
1. `VaultConnector` globs `**/*.md` under `SECONDBRAIN_VAULT_PATH` (`~/Obsidian-Vault/main-vault`) and
   applies `DEFAULT_EXCLUDES` (`.obsidian`, `.trash`, `Inbox/*`, templates, the aggregated task files…).
2. `parse_markdown` (python-frontmatter) strips the YAML frontmatter. Only `title` (used as the note
   title) and `date` (used as `note_date`) are used downstream.
3. `note_folder` is the first path segment.
4. Notes are chunked by heading, given optional Haiku context blurbs, embedded, and written to
   Chroma + FTS5.

**Indexing has one owner: the API process.** ChromaDB `PersistentClient` is single-process. The
daily sync and `make index` call `POST /api/v1/index` → `_run_indexing` (`api/index.py`), which
reindexes incrementally (mtime + sha1 via `index_tracker`) and takes **no** lock.
`check_and_reindex` (`api/dependencies.py`, which uses the `.reindex_needed` trigger and
`.reindex_lock`) is only called from the deprecated Gradio `ui.py`. Never open the stores from a
second process.

## Current state
As of 2026-11-29:
- Phases 0–4 are delivered (ENGAGE-1 #12, FEED-1 #13, PRs #14–#15). Specs 001–004 are PRs #16–#22.
- **Specs 001–004 and 006–010 are Implemented.** Spec 005 (dev-tooling scout) was Abandoned in
  favour of Radar (`~/code/radar`, ADR-011).
- **FEED-2 slice 1 is delivered** (spec 006 + spec 009, PR #28, `70661d3`): 👍/👎 and first-click
  signals in `feed.db` with keyword snapshots, one-tap save to vault through KLIB-1, a "why ranked"
  breakdown, no ranking change. **Slice 2** (the learning rule) is drafted only if the **day-28
  check on 2026-12-26** shows ≥ 15 `up` + `down` rows: `sqlite3 data/feed.db "SELECT value,
  COUNT(*) FROM feed_signals GROUP BY value"`. Brent's own test vote on an ESPN item counts unless
  he cleared it.
- **FEED-6 is spec 010 (Implemented), PR #30** from `feat/feed-6-radar`. It has not merged yet.
  - What it is: a read-only proxy over Radar's local `/v1` API (`secondbrain/radar/`,
    `api/radar.py`), a `/radar` page, and a brief line for Radar's latest *complete* run. The digest
    gets a segment but never a count, so Radar never pushes (ADR-015).
  - It's off by default.
  - Rollout after merge: set `SECONDBRAIN_RADAR_ENABLED=true` in `.env`, `npm run build`, restart
    the api and ui services, then QA `/radar` on desktop and phone.
  - Deferred: the Lows in spec 010's Risks, plus `docs/optimizations/feed-6-radar-backlog.md`. The
    top item is an overall deadline on the brief's Radar calls.
  - After merge, delete the stale untracked `docs/specs/005-*.md` in the main checkout. Main now
    holds the Abandoned 005 record.
- Recall eval baseline (2026-11-23): PASS, recall@1 0.91, MRR 0.94, warm p95 about 143 ms, over 44 Witt
  notes / 1108 chunks with the MRR gate on.
- Anthropic: specs 007/008 cut context-blurb spend. Brent raised the workspace limit to $15 on
  2026-11-29. Confirm the `context_generation` cost after the next daily sync.
- **Next:** merge PR #30 (FEED-6) and do its rollout. See the deferred lists in specs 004, 006, 009
  and 010, and in `docs/optimizations/`.

## Domain notes
**Known issues (2026-11-21):**
- **Langfuse is optional.** Fixed by spec 002 (start script plus retries). The API still probes
  Langfuse only at its own startup and falls back to JSONL only (PR #14), so the script restarts
  the API once Langfuse is healthy. Nothing may depend on Langfuse.
- **Repo plists match the installed ones** (spec 003). `make install-ui-service` doesn't build
  `frontend/.next` first, so run `npm run build` before installing on a fresh clone.
- **Witt indexing policy (spec 001):** `Witt/Logs/*` is excluded from the index. Every other Witt
  note is indexed and recallable after the next hourly index run.
- **Traceloop logs `Error initializing MCP instrumentor`** at API startup since `mcp` 2.x became a
  dependency (spec 001). It's harmless: Traceloop's MCP instrumentor expects the 1.x API.
- **FTS5:** never use content-sync triggers with `INSERT OR REPLACE`. Use an explicit `'rebuild'` after writes.
- **Tailwind v4:** no custom CSS outside `@layer` in `globals.css`.
- **`answer_stream()`** still blocks the event loop during token generation (acceptable for one user).
- **trace-eval** (`~/code/trace-eval/tests/integration/test_secondbrain_validation.py`, 9 tests) reads
  `data/traces/*.jsonl` directly, so the trace JSONL format is an external contract. The tests skip,
  rather than fail, if the directory is missing.

## Checks
- Reset mutable module state with a fresh value per test (a fixture or monkeypatch), never a module-level `patch(target, {...})` shared across tests. — prose: a test-writing judgement no linter catches; the `vault` fixture in tests/test_radar_line.py shows the pattern
