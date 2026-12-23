# Operator guide

## Inspect live results

1. Register a named account in the local app. Verify the identity before promoting anyone. Guest accounts cannot become administrators.
2. In PowerShell at the root of the Desktop project, replace USERNAME with that account name and run `.\.venv\Scripts\python -m scripts.manage admin USERNAME`. This invalidates its existing sessions.
3. Sign in again and open [Evaluations](http://127.0.0.1:8000/report.html). The Operations section includes the latest 24 hours, capped at 10,000 events. Use **Refresh metrics** for new traffic. For a terminal view, run `.\.venv\Scripts\python -m scripts.manage metrics` without promoting anyone.
4. Inspect request counts, refusals, internal answer errors, fallback counts and p95 processing latency. Provider token counts include reported usage on successful answer selections. Votes reflect all retained conversations. Counts exclude validation errors and requests rejected before inference. Use provider-side budgets for hard spending limits.
5. Correlate the X-Request-ID response header with the server logs. The application omits full questions and credentials from its operational events. It stores chat text in the application database. Protect this database and its backups. Feedback remains until the related messages are removed.
6. Revoke access with `python -m scripts.manage revoke USERNAME`. Use `python -m scripts.manage reset USERNAME` only after verifying account ownership. The new password prompt is hidden. There is no public password-reset API.

## Data and model updates

- The runtime reads an immutable pair of knowledge files. The version identifies their joint content. Run `python scripts/models.py` to install pinned, verified ONNX weights and tokenizer files. Keep models and the generated vector cache outside Git. Local development can fall back to lexical retrieval if models are missing. Production refuses that fallback.
- Run `python -m playwright install chromium --only-shell` once. The Desktop checkout already has a browser under .runtime. To use it in PowerShell, set `$env:PLAYWRIGHT_BROWSERS_PATH="$PWD\.runtime\browsers"`.
- The scheduled GitHub check runs weekly on Mondays at 01:35 UTC. It flags drift in its log and fails when quality checks fail. It has read-only repository permissions. It does not publish crawled data, change the branch or deploy. Review Actions notifications and run the local refresh when content changes.
- For a reviewed text PDF, place a file and matching .url file under data/approved. The URL must identify the source PDF on the institute HTTPS domain. Pages get distinct citations. Scans require human-reviewed OCR before ingestion. Keep raw documents out of Git. Change the route allowlist only in code review.

## Database and release checks

- Use a fresh database. The old project's identities and bearer tokens are not imported. Startup creates the baseline and migration 2 adds per-chat message ordering. Future incompatible changes require explicit migrations. Use a disposable TEST_DATABASE_URL for PostgreSQL tests. Never set it to a real application database.
- Development SQLite backups use `python -m scripts.manage backup` and run an integrity check. Verify restoration on a temporary database before replacing any data. For hosted PostgreSQL, enable encrypted backups and point-in-time recovery and rehearse restoring a separate instance before launch.
- The long-running service prunes expired guests and sessions hourly. A one-off cleanup is `python -m scripts.manage prune`. Guest access ends after 12 hours. Inactive chats and operational events expire after 30 days. Account deletion cascades to retained conversations. Hosted backup retention is a separate setting.
- The included Dockerfile targets a persistent Python 3.12 service with a writable vector cache. The original Vercel entry point remains for reference. The original serverless deployment setup excludes the local models and cannot be assumed to run this build. A hosting decision and sizing test are required before rollout.
- Production requires APP_ENV=production, an exact HTTPS APP_ORIGIN without path, a separate TLS-enabled PostgreSQL DATABASE_URL and installed inference weights. Use a managed secret store. LLM_PROVIDER defaults to local. For remote synthesis set LLM_PROVIDER=groq and GROQ_API_KEY through the server secret store. The default model is openai/gpt-oss-120b. Groq generation falls back to local text. Gemini and OpenAI remain optional excerpt selectors with an explicit comma-separated LLM_FALLBACKS list. The local .runtime/groq.env helper only applies to the development preview when LLM_PROVIDER is unset. Review privacy and retention terms first.
- Set network timeouts, HTTPS termination, forwarded-client trust for your exact proxy and edge rate limits. The sample launch disables forwarded headers. Without a trusted proxy configuration all clients behind one proxy share its IP quota. Set database capacity for six pool connections per process and test under representative traffic.
- Monitor /healthz and /readyz from outside the deployment. Connect alerts for readiness failures, elevated 5xx responses, latency, stale snapshots and provider budget usage. Establish thresholds from real traffic. External alert routing, billing limits, recovery drills and independent security review still require the chosen host.
- Deployment requires explicit project-owner approval after local review. No production credentials or deployment automation are included.

## Monthly local refresh

The local preview started by `Start CampusBot.cmd` watches immutable releases. Keep the original data and private .runtime catalogue in place. The monthly updater requires the crawler environment, Chromium in .runtime/browsers, local search models, the frozen sample, saved candidate answers and Groq replay cache. Changed answers also need .runtime/ragas-env and the pinned local Ollama model. No Codex session, deployment or notification service is involved.

From the project folder in PowerShell, use these commands.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/schedule.ps1 install
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/schedule.ps1 status
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/schedule.ps1 run
.\.venv\Scripts\python.exe -m scripts.refresh status
.\.venv\Scripts\python.exe -m scripts.refresh run
.\.venv\Scripts\python.exe -m scripts.refresh rollback
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/schedule.ps1 disable
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/schedule.ps1 remove
```

The updater runs on the first day of each month at 04:00 local time under the current interactive account. The installer keeps the existing task name `CampusBot-Adv-Daily` so it replaces the daily trigger in place. Windows can catch up after a missed start once signed in. It ignores overlaps. A file lock also excludes concurrent manual runs. The supervisor allows 50 minutes per attempt, with one retry after 15 seconds on collection failure. The task stops after two hours. Omit the scheduled run command when running manually.

Watch [Knowledge updates](http://127.0.0.1:8000/report.html#updates) or [local JSON](http://127.0.0.1:8000/api/refresh). The page polls every 15 seconds and caches the schedule for one minute. Check [readiness](http://127.0.0.1:8000/readyz) for the served release. The dashboard's saved RAGAS charts describe the frozen baseline. The update panel shows the latest attempt and mean changes in score units. A missing comparison means there is no new quality result.

The crawler reads the institute SPA route list, homepage tabs and four programme landing pages sequentially, capped at 350 SPA routes. Unexpected redirects, incomplete responses, untrusted content, more than 5% loss of routes, pages, chunks or faculty, lost placement years, lost wardens and unsupported curated evidence block promotion. Review club excerpts and programme assumptions in backend/rag when evidence changes. Only approved local PDFs are included in the core. New linked PDFs need review.

The gate requires all 128 offline checks and no mean decrease across eight metrics on the exact frozen 200. It compares answer, provider, evidence and URLs. Changed rows use local RAGAS. Missing Groq completions block promotion without spending quota. Check .runtime/refresh/work/review.json for case IDs and .runtime/refresh/worker.log for private diagnostics. Do not commit or share these files. Investigate stale references against the source before separately reviewing benchmark changes. Never overwrite the frozen answers to pass the gate.

Retry with the manual run command. A matching incomplete crawl resumes for two hours. After correcting suspect source data, wait for the next monthly crawl or rename the stopped work folder to force a fresh collection. Releases live under .runtime/refresh/versions. The app validates before switching, keeps in-flight requests on their original pipeline, and reverts on load or readiness failure. Use rollback to switch to the preceding version and disable the task to pause automatic promotion. Keep both referenced versions. The weekly GitHub check uses its own disposable checkout.
