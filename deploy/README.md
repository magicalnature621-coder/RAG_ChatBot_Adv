# CampusBot on a single Linux host

Use this only after deployment approval. The desktop schedule and cloud timer are independent. No Git push deploys the stack. The default Dockerfile target is still the web server. The Compose stack adds a separate refresh image, PostgreSQL, Ollama and Caddy.

## Before provisioning

Use a Linux VM with Docker Engine and Compose v2+, persistent disk, systemd and a public hostname. Check the cloud console's free allowance, regional capacity, storage and network costs before creating anything. ARM64 needs a native acceptance test. Allow public TCP 80 and 443 only for the proxy, restrict SSH to administrators, and keep PostgreSQL, Ollama and port 8000 private. DNS must point at the host. The dedicated proxy network uses 172.29.63.0/28. If it conflicts, update the subnet, Caddy address and trusted proxy IP together.

Generate the private seeds once from the verified Windows project with Ollama's pinned judge installed. An existing cloud-seed directory is never overwritten.

```powershell
.\.venv\Scripts\python.exe -m scripts.cloud_seed
.\.venv\Scripts\python.exe -m scripts.cloud_judge
```

The runtime seed includes the private catalogue, original fallback, verified release, 200 frozen cases, their reference data and only matching completion cache entries. The judge seed contains the exact Ollama model layers with licenses. Keep both private. Transfer only .runtime/cloud-seed and .runtime/cloud-judge over authenticated SSH to /srv/campusbot/runtime and /srv/campusbot/judge respectively. Do not transfer the entire .runtime directory, databases, access tokens, browser profiles, or chat logs. Never replace an existing server's live runtime during an upgrade.

## First boot

Check out the verified advanced repository at /opt/campusbot. Run as a trusted operator on the Linux host. Set the runtime directory owner to UID/GID 10001, with owner-only access. Keep the judge directory root-only. Put a copy of deploy/.env.example at /etc/campusbot.env with mode 0600. Edit it on the host. Use a random 64-character hex PostgreSQL password, a hostname without scheme or path, and one to five Groq keys belonging to the operator. Never paste secrets in chat, logs or Git. PostgreSQL has no network interface exposed to clients and authenticates through a private SCRAM-protected Unix socket shared with the two app containers. For an external database, use a TLS-verified connection instead.

```sh
cd /opt/campusbot
chown -R 10001:10001 /srv/campusbot/runtime
chmod 700 /srv/campusbot/runtime /srv/campusbot/judge
campus() { docker compose --env-file /etc/campusbot.env -f deploy/compose.yaml "$@"; }
campus --profile maintenance config -q
campus --profile maintenance build
campus up -d db ollama web
campus run --rm -T refresh python -m scripts.cloud_check
campus ps
```

Stop if the check fails. It rebuilds from the saved crawl, runs the offline tests and exact replay, checks the Ollama digest, encoder, RAGAS protocol and headless browser, and cannot promote. Verify the server has enough memory. Confirm clock sync, free disk and VM architecture. Only after approval and checks, enable HTTPS and the schedule.

```sh
campus up -d proxy
install -m 644 deploy/campusbot-refresh.service deploy/campusbot-refresh.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now campusbot-refresh.timer
systemctl list-timers campusbot-refresh.timer
```

Register the intended operator via HTTPS, verify identity, and run `campus exec web python -m scripts.manage admin USERNAME`. The admin panel is at /report.html#updates. It displays the active version, sample means and latest deltas. Saved report charts remain historical. The next date is the planned first of the month at 04:00 India time. Check systemd for actual timer state and retries. Desktop Langfuse tracing stays disabled in production.

## Refresh policy and recovery

The systemd timer catches missed starts after boot. A failed service retries once after 24 hours. Concurrent runs are locked out. The supervisor retries crawl failures once and limits each Linux worker attempt to three hours. A matching Linux checkpoint resumes for up to two days. Release files and embeddings persist in the runtime bind mount. PostgreSQL and Caddy use named volumes. Back up the database and runtime privately before upgrades, test restores and monitor disk use. Never use compose down -v on the live host.

The monthly worker checks the source inventory, tables and curated evidence. It reuses exact cache hits and, only when REFRESH_GROQ=1, sends eligible uncached prompts through the same privacy filters and response validation as chat. This setting is enabled in the cloud stack only. References and judge inputs stay local. Calls count against the same database-backed budget as chat. Credentials are tried in order for authentication, network and temporary service failures. HTTP 429 pauses provider attempts for the requested cooldown. Five keys do not multiply an organization's quota. Use an account on a free plan with no paid overage enabled. Set REFRESH_GROQ to 0 to fail closed on missing completions.

Only the 200 frozen cases are eligible for comparison. New inputs receive local RAGAS scores. Stale labels, invalid answers, missing scores or a drop in any tracked mean block publication. The app loads and checks the candidate before switching, and readiness failure restores the previous release. No code changes or container restarts are needed for accepted knowledge updates. Monthly crawls do not retrain model weights.

```sh
systemctl start campusbot-refresh.service
journalctl -u campusbot-refresh.service -n 30
campus run --rm -T refresh python -m scripts.refresh status
campus run --rm -T refresh python -m scripts.refresh rollback
```

Run these individually as needed. Pause the timer before an operator rollback. Inspect private runtime/refresh/worker.log and work/review.json for failures. Keep active and previous releases, the original fallback and all required caches. After the first verified cloud refresh, the separate Windows task may be disabled using scripts/schedule.ps1 disable.
