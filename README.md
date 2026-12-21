# CampusBot · IIIT Kottayam

An independent campus assistant built from [RAG-Chatbot at c55c58f](https://github.com/magicalnature621-coder/RAG-Chatbot/tree/c55c58fa88889abe4516f875a9d4703451bd6cc3). The original repository and its deployment remain separate. Verify consequential information with [IIIT Kottayam](https://iiitkottayam.ac.in/#!/home).

## Run locally

Use Python 3.12 on an x86-64 machine. The Desktop copy already has the environment and model files. Double-click **Start CampusBot.cmd** after stopping an existing instance. For a new checkout in Windows PowerShell, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -c constraints.txt -r requirements-dev.txt
.\.venv\Scripts\python scripts/models.py
.\.venv\Scripts\python run.py
```

Open [the app](http://127.0.0.1:8000/) and ask a question to begin a private guest session. For persistent history, sign in first. The default uses local inference and needs no provider key. On Linux use python3.12, activate the environment with `source .venv/bin/activate` and replace the Windows interpreter paths with `python`.

## Use Groq on the Desktop preview

1. Create a key in the [Groq Console](https://console.groq.com/keys). Double-click **Configure Groq.cmd** in the project folder. It opens `.runtime/groq.env` in Notepad.
2. Paste the key immediately after `GROQ_API_KEY=` on one line, save and close Notepad. Treat this local plaintext file as a password. It is excluded from Git and the frontend. Never paste the key into chat or a support ticket.
3. Start **Start CampusBot.cmd** if needed. If CampusBot is already running, refresh [the local chat](http://127.0.0.1:8000/). **Groq configured** means a key is present. Ask “How long is the M.Tech programme?” and look for **Answered with Groq** to verify a successful response. In Langfuse, open **Generation → Metadata** to inspect the provider, token count or fallback_reason. A 401 indicates an authentication problem. A 429 indicates rate limiting. Allow 45 seconds for the provider cooldown after an API error.
4. To disable Groq, clear the value after the equals sign and save. The local preview checks this file on each new question. An explicit LLM_PROVIDER environment setting takes precedence, including LLM_PROVIDER=local.

When enabled, eligible questions and selected source excerpts go to Groq's GPT-OSS-120B. The app skips obvious secrets and contact details, but filters can miss personal data. Avoid private information. Directory cards, placement statistics and fee tables stay local. The backend adds citations from the supplied records and checks for unsupported numbers, missing programme names and low word overlap. These checks cannot guarantee factual accuracy. Errors or validation failures use the existing local answer. The defaults limit remote requests to 100 per day and reserve an estimated daily budget of 200,000 tokens. Provider limits may be lower.

The saved RAGAS results and command-line evaluations use the local pipeline. They do not measure the quality of generated Groq answers.

## Inspect a local question with Langfuse

For optional local monitoring, start Docker Desktop and double-click **Start Langfuse.cmd** before **Start CampusBot.cmd**. Open [Langfuse](http://127.0.0.1:3000/project/campusbot/traces) with the account in .runtime/Langfuse-login.txt. Ask a new question and select **View trace ↗**. See the [monitoring guide](LANGFUSE.md) for retrieval, answer generation, privacy, test instructions and how to turn tracing off.

## Directory and full-site search

The Desktop installation has the local catalogue. A new clone starts with faculty names, warden assignments, degree facts and the core search index. Published contacts and the full site catalogue stay outside Git. To build them, run the following from the repository root after installing the development requirements.

~~~powershell
$env:PLAYWRIGHT_BROWSERS_PATH="$PWD\.runtime\browsers"
.\.venv\Scripts\python -m playwright install chromium --only-shell
.\.venv\Scripts\python -m scripts.collect_site
.\.venv\Scripts\python -m scripts.index_site
.\.venv\Scripts\python -m scripts.site_evaluation
~~~

Restart the app after indexing. Use --resume with collect_site only for an interrupted crawl. Check .runtime/manifest.json for exclusions. Keep the staging files, detailed test results, full catalogue and contact records out of Git. For containers, mount the generated directory.json, programmes.json, library.json and manifest.json individually as read-only files under /app/.runtime/ before startup. The base refresh job does not update these files.

1. A general hostel paragraph used to hide names and assignments. The [residence tables](https://iiitkottayam.ac.in/#!/campus/hostel) name 16 residences in six groups. The overview describes 14 hostels. CampusBot shows this discrepancy and separates the chief, lead, standby and assistant roles.
2. [Faculty cards](https://iiitkottayam.ac.in/#!/faculty) are searchable by name, role or room. Warden cabins come from unique faculty matches by published email or name. Two faculty profiles fill missing contact fields. Unavailable details display as “Not listed.” Ask for “faculty including former faculty” to include past staff members.
3. Degree questions use the [M.Tech](https://mtech.iiitkottayam.ac.in/), [doctoral](https://phd.iiitkottayam.ac.in/), [e-M.Tech](https://emtech.iiitkottayam.ac.in/) and [integrated](https://imtech.iiitkottayam.ac.in/) portals. Combined questions cite both sources. The M.Tech FAQ includes FinTech while the main course cards omit it. Confirm intake availability with the institute.
4. The [site coverage report](http://127.0.0.1:8000/coverage.html) includes questions per distinct indexed page, missing routes and directory consistency checks. To exercise the UI against this snapshot, start the app and run python -m scripts.check_browser in the same environment.

Route discovery covers concrete Angular routes, tab links from the homepage and four programme portal landing pages. PDF contents, parameterized viewers, external sites, authenticated areas and unlinked pages are outside this inventory. Duplicate content and redirects are counted once. The saved report describes the collection used for that run.

The local .runtime/site-evaluation.json contains questions, expected phrases, expected and returned source URLs, and individual results. The public frontend/site-evaluation.json contains only summary data and per-page totals. Retrieval checks the citations returned by the complete pipeline. Generation checks normalized expected text in the extractive response. The 97 direct questions use reviewed facts, 105 short-page checks use three variants of five questions per page, and 3,045 automated checks supply a title and a quoted clue and look for adjacent withheld words. These source-assisted checks are easier than open-ended student questions. They were used for tuning and cannot establish general answer accuracy. The directory audit compares each response to the imported record and cannot detect errors on the institute website.

## RAGAS on the local benchmark

Open [Evaluations](http://127.0.0.1:8000/report.html#ragas). Choose a question type or a page and expand the comparison table to see what changed. The app only serves aggregate scores. The local export includes real questions, excerpts, answers and directory details. Treat those files as private. No external trace collector is configured.

Build the site catalogue and run the site evaluation first. The app environment runs the pipeline and pinned MiniLM encoder. A second environment keeps RAGAS dependencies out of the web service. From the project root, run these PowerShell commands for a fresh evaluator.

~~~powershell
.\.venv\Scripts\python -m venv .runtime\ragas-env
.\.runtime\ragas-env\Scripts\python -m pip install -r requirements-ragas.txt
.\.venv\Scripts\python -m scripts.ragas_export current
.\.runtime\ragas-env\Scripts\python -m scripts.ragas_score current
~~~

For another comparison, capture both commands with the label **baseline** before changing code, then repeat with **current** after changes. Archive the previous .runtime/ragas folder first to preserve past runs. The exporter freezes the original labels and checks the snapshot ID. The scorer validates the questions and exported answers, skips external tracing, and publishes frontend/ragas.json only on completion. For a question-level review, join scores.json and answers.json in .runtime/ragas/current by id.

- [RAGAS ID-based precision](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/) and [recall](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_recall/) measure the final cited page set. They do not measure top-k ranking. Some residence and directory answers cite a useful second source outside the original labels. Both ID metrics use the legacy API in 0.4.4. Review them before upgrading to 1.0.
- SemanticSimilarity compares the response embedding with a reference embedding. The 3,045 passage references use the source span around the clue and held-out phrase. The other 202 references are short fact labels. The encoder processes long answers in chunks, then averages vectors by chunk length. Low similarity to a single number or name can occur even when a longer answer contains it.
- StringPresence checks each expected phrase in the response and again in the citation excerpts. Token normalization removes punctuation and case. Scores average first per question and then over the selected set. This measures expected phrase coverage, including punctuation-insensitive matches. No external LLM judge was used. Faithfulness, AnswerRelevancy and AnswerCorrectness require separate judge-based evaluation and are not implied by these scores.
- The first comparison used the same 3,247 questions before and after fixes. These were used during development. For release decisions, collect independent student questions with complete model answers and review real failures.

## What changed, step by step

| Step | Original limitation | How the new app handles it |
| --- | --- | --- |
| 1. Access | One demo identity and shared browser-controlled settings | Isolated guests, account ownership checks and an operator CLI. The public API cannot write keys or crawl websites. |
| 2. Sessions | Long-lived bearer tokens in browser storage | A random HttpOnly, SameSite cookie, hashed token storage, 12-hour expiry and logout revocation. Production requires HTTPS and adds Secure cookies. New passwords use Argon2id. |
| 3. Resource limits | No per-user request budgets | Database-backed quotas, size caps, concurrency bounds and a reserved daily allowance per remote attempt. |
| 4. Ingestion | Fragile table extraction, repeated contact lists, partial failures | A separate browser job collects 19 selected pages plus two structured sources. Table columns retain years, directory entries distinguish former staff and a failed candidate is rejected. |
| 5. Search | Token hashing, keyword boosts and fixed windows | BM25 and [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) retrieve candidates. A [cross-encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) reranks up to 12. Short headings and table lines guide chunking. Document vectors are cached by content and model revision. |
| 6. Answers | Returned links could include unused passages | Structured questions use labelled records. Other responses quote selected passages and cite only those passages. Follow-ups reuse recent subjects and years. Weak evidence can trigger refusal. |
| 7. Model safety | Unrestricted prose, provider errors displayed and long sequential timeouts | Local evidence is the default. Groq can compose cited answers. Other providers select excerpt IDs. A 16-second wait limit, cooldown and local fallback contain provider failures. |
| 8. Database | Unbounded history reads and new connections per query | Paginated history, bounded context, transactional message pairs, indexes and a PostgreSQL connection pool. SQLite is for development. |
| 9. Interface | External scripts and limited user controls | Self-hosted UI, responsive sidebar, progress updates, stop waiting, ask again, copy, voting, account and conversation deletion. Speech input depends on the browser. |
| 10. Quality | No repeatable answer benchmark | Frozen placement facts, source and excerpt checks, unknown questions, database tests, a small concurrent smoke test and CI. |
| 11. Operations | No request-level visibility | Health and readiness endpoints, request IDs, outcome and latency metrics, a saved report and an administrator dashboard. |

Local responses use templates or source excerpts. Optional Groq answers are validated before display. The app does not stream partial model text. Stopping a request in the browser stops waiting for it. Work already running can still finish and save. Search targets English. Broad multilingual support and OCR are outside the tested scope.

## Evaluation

Select **Evaluations** in the sidebar or open [the report](http://127.0.0.1:8000/report.html). Filter by category and expand a question to inspect the expected page, expected phrases and elapsed time. Regenerate it from the project root with

```powershell
.\.venv\Scripts\python -m scripts.evaluate
.\.venv\Scripts\python -m pytest -q --cov=backend
.\.venv\Scripts\python -m scripts.load_check
```

The report is written to `frontend/evaluation.json`. The benchmark includes 80 templated placement checks over 20 facts, 7 admission checks, 24 page-search questions and 15 expected refusals. These were used for tuning. They are not independent accuracy estimates. The search group measures page rank directly on normalized queries, separately from answer routing. Precision@5 counts the fraction of the first five passages from the labelled page. A high recall can coexist with modest precision. Matching phrases and URLs cannot verify every claim or prove a date is current.

Add reviewed cases to `tests/questions.tsv` using the existing route, expected phrase and question format. Maintain a separate unseen student test set for sign-off. Compare each group before and after a change. The saved report and the most recent CI artifact can differ.

## Operations

Read [OPERATIONS.md](OPERATIONS.md) for live monitoring, refresh, backup, deployment checks and known constraints. No deployment workflow is enabled.
