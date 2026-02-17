# hnbot

Personal Hacker News digest bot that sends global and personalized AI summaries to Discord.

## Why this project

Keeping up with Hacker News daily is useful but noisy. This project helps by:

- Sending a short, high-signal daily-style digest on demand in Discord.
- Splitting updates into global importance and personal relevance.
- Learning preferences from simple upvote/downvote feedback.

This is a personal project built in public as open source.

## V1 scope

- Discord-first bot with `/digest`, `/stats`, and `/config` commands.
- One digest output with two sections in one message:
  - Global summary
  - Personalized summary
- Configurable bulletin count (default `5` per section).
- HN API only (no linked article scraping in v1).
- Summaries use story details + top `10` comments.
- Voting buttons on every bulletin (`upvote` / `downvote`).
- Personalization starts after `20` votes:
  - Before 20 votes: fallback global-style recommendations with a learning label.
  - After 20 votes: 70/30 mix (personalized + broadly important).
- No same-day duplicate stories across sections.
- Cross-day duplicate suppression window: `3` days.

## Tech stack

- Language/runtime: Python
- Dependency manager: `uv`
- Bot framework: `discord.py`
- Data source: official HN API via Firebase SDK (with automatic REST fallback when ADC is unavailable)
- Storage: JSON + JSONL files (local-first)
- Config system: 12-factor (environment-driven)
- Quality tools: `ruff`, `mypy`, `pytest`
- Deployment path: local-first with Dockerfile

## High-level architecture

- `ingest`: fetch from `top`, `best`, and `new` feeds; hydrate stories/comments.
- `rank_global`: weighted score using points, comments, and recency.
- `summarize`: provider-configured LLM pipeline with style presets.
- `personalize`: embedding-based preference scoring from votes, with 30-day decay.
- `delivery_discord`: render digest, register vote buttons, handle commands.
- `state`: persist config, runs, votes, digests, and profile data in local files.
- `ops`: partial-failure posting, Discord DM failure alerts, daily state backups.

## Command behavior (v1)

- `/digest`
  - Generates both sections.
  - Posts one message per bulletin with vote buttons attached to that bulletin.
  - Fetches fresh HN data on each run.
  - Posts in the current channel.
  - Uses a 10-minute cooldown.
  - Runs 14-day retention pruning + backup snapshot after successful run.
- `/stats`
  - Default window: last 14 days.
  - Reports overall and per-section engagement.
  - Engagement metric: voted bulletins / delivered bulletins.
- `/config` (owner only)
  - Manages bulletin count, provider selection, and style preset.
  - Style presets: `brief`, `standard`, `deep`.
  - Running `/config` with no args shows current runtime config.

## Implementation roadmap

- [x] Bootstrap project skeleton (`uv`, package layout, quality tooling)
- [x] Implement HN ingestion + normalization + ranking
- [x] Build summarization interface (provider configurable)
- [x] Add Discord command layer and digest renderer
- [x] Add voting flow and personalization activation logic
- [x] Add `/stats`, retention, JSONL logs, and backups
- [x] Add Dockerfile and local run workflow

## Getting started

### Prerequisites

- Python 3.12+
- `uv`

### Setup

1. Copy environment template:
   - `cp .env.example .env`
2. Fill required values in `.env`.
   - `HNBOT_PROVIDER` and `HNBOT_MODEL` are required.
   - `HNBOT_HN_DATABASE_URL` defaults to `https://hacker-news.firebaseio.com`.
   - Set `HNBOT_DISCORD_GUILD_ID` for fast guild-scoped slash command sync during testing.
   - `HNBOT_EMBEDDING_PROVIDER=same` uses OpenAI embeddings when provider is OpenAI, and local embeddings when provider is Anthropic.
   - If using `HNBOT_EMBEDDING_PROVIDER=openai`, set `HNBOT_EMBEDDING_MODEL` and `OPENAI_API_KEY`.
3. Install dependencies:
   - `uv sync --extra dev`

### Run

- Bootstrap only (create state files and exit):
  - `uv run hnbot --bootstrap-only`
- Start Discord bot:
  - `uv run hnbot`

### Observability

- Live logs stream to terminal (`HNBOT_LOG_LEVEL`, default `INFO`).
- Full plain logs: `data/app.log`.
- Structured event logs: `data/app_events.jsonl`.
- Run metadata: `data/runs.jsonl`.
- Digest payload history: `data/digests.jsonl`.
- Vote events: `data/votes.jsonl`.

### Quality checks

- Lint: `uv run ruff check .`
- Type check: `uv run mypy src`
- Test: `uv run pytest`

### Docker (local-first)

- Build image: `docker build -t hnbot:local .`
- Run container:
  - `docker run --rm --env-file .env -v "$(pwd)/data:/app/data" hnbot:local`

## License

MIT - see `LICENSE`.
