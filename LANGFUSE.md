# Monitor questions on your laptop

## Start and sign in

1. Install the app using [the README](README.md) and start Docker Desktop with Linux containers. Leave ports 3000 and 8000 free for Langfuse and CampusBot. Double-click **Start Langfuse.cmd**. The first start downloads images, initializes the databases and creates a private project. On later starts, it reuses local data.
2. Open [the trace list](http://127.0.0.1:3000/project/campusbot/traces) and sign in using the initial account in `.runtime/Langfuse-login.txt`. Keep the file and the entire .runtime directory private. The password in that file is the initial one, even if you change it later.
3. Start or restart **Start CampusBot.cmd**. Refresh [the chat](http://127.0.0.1:8000/). Ask “Which M.Tech programmes are available?” and choose **View trace ↗** below the answer. Wait a few seconds for ingestion. If a signed-out tab shows an access message, select **Sign In** and reopen the link in the same browser.

The Windows launcher runs the equivalent of `python -m scripts.langfuse_local start` in the project environment. On other systems use that command with Docker Compose available, followed by `python run.py`. The monitor is opt-in for local preview. It is disabled under test and production settings.

## Inspect the answer

In **Tracing**, filter **Is Root Observation** to **True** for one row per question. Use the time range and refresh controls to find recent requests. A session groups follow-up questions in the same conversation.

| Select | What to inspect | What could explain a bad answer |
| --- | --- | --- |
| CampusBot question | Question, answer, outcome, snapshot and elapsed time | A refusal appears as a warning. A failed request can have incomplete evidence. |
| Retrieval | Compare the original question and resolved query. Expand candidates and cited_evidence under Output. Check snippets, URLs and any ranking scores. | Missing relevant evidence points to the index, query resolution or ranking. Structured lookups show selected records and may have no ranking scores. |
| Generation | Compare input sources with the returned text. Inspect Metadata for route, method, provider and duration_ms. | If correct evidence is present, check selection and formatting. Local extraction and templates can finish in less than a millisecond. For Groq, check provider and reported_tokens. If the local fallback ran, inspect fallback_reason for budget, timeout, HTTP or validation errors. |
| Scores | Click Helpful or Not helpful in CampusBot and look for the helpful score on the trace. | This is a user vote. It does not establish factual accuracy. |

[Evaluations](http://127.0.0.1:8000/report.html#ragas) shows offline RAGAS results. The live traces do not assign an automatic correctness score. To investigate a regression, compare the cited text with the answer and add a reviewed question to the offline evaluation.

## Data and delivery

- The monitor attempts one trace per new question that reaches the answer pipeline, including refusals and errors. Old chats, invalid requests and rate limits before the pipeline are excluded.
- The exporter sends [OpenTelemetry traces](https://langfuse.com/integrations/native/opentelemetry) and votes to 127.0.0.1 only. The [Docker Compose stack](https://langfuse.com/self-hosting/deployment/docker-compose) publishes only the web port on loopback. This setup does not enable any external model provider.
- The queue stores masked payloads in .runtime/langfuse-queue.sqlite. Common email addresses, long phone numbers and suspected secrets are filtered. Session identifiers are hashed. Names and other personal details may remain. Avoid entering sensitive information.
- Treat Langfuse data as private. This setup has no [automatic trace expiration](https://langfuse.com/docs/administration/data-retention). Review disk usage in Docker Desktop and delete unwanted traces separately. Deleting a chat leaves its traces intact. The app only keeps trace links and feedback mapping for 30 days. Keep the generated .runtime/langfuse.env with any private backup of the Docker volumes.
- The app retries temporary delivery failures for up to 24 hours. Expired jobs, invalid payloads and local storage errors can leave gaps. If a trace is missing, refresh the list, check the time filter and check the CampusBot logs. An active View trace link alone does not confirm delivery.

## Verify or turn off

From the project directory with the environment active, run `python -m scripts.check_tracing` while both services are running. It requires Playwright Chromium, sends a real test question as a fresh guest, saves a Helpful vote, reopens the chat, checks signed-out access and verifies the observations and vote using the local API. This leaves a test trace.

To stop collection, run `python -m scripts.langfuse_local disable` and restart CampusBot. To also stop the local containers, run `python -m scripts.langfuse_local stop`. Stopping containers alone keeps the app queue active. Both commands preserve stored traces. Run the start steps to enable monitoring again.
