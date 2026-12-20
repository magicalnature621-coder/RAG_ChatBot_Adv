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

## What changed, step by step

| Step | Original limitation | How the new app handles it |
| --- | --- | --- |
| 1. Access | One demo identity and shared browser-controlled settings | Isolated guests, account ownership checks and an operator CLI. The public API cannot write keys or crawl websites. |
| 2. Sessions | Long-lived bearer tokens in browser storage | A random HttpOnly, SameSite cookie, hashed token storage, 12-hour expiry and logout revocation. Production requires HTTPS and adds Secure cookies. New passwords use Argon2id. |
| 3. Resource limits | No per-user request budgets | Database-backed quotas, size caps, concurrency bounds and a reserved daily allowance per remote attempt. |
| 4. Ingestion | Fragile table extraction, repeated contact lists, partial failures | A separate browser job collects 19 selected pages plus two structured sources. Table columns retain years, directory entries distinguish former staff and a failed candidate is rejected. |
| 5. Search | Token hashing, keyword boosts and fixed windows | BM25 and [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) retrieve candidates. A [cross-encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) reranks up to 12. Short headings and table lines guide chunking. Document vectors are cached by content and model revision. |
| 6. Answers | Returned links could include unused passages | Structured questions use labelled records. Other responses quote selected passages and cite only those passages. Follow-ups reuse recent subjects and years. Weak evidence can trigger refusal. |
| 7. Model safety | Unrestricted prose, provider errors displayed and long sequential timeouts | Local evidence is the default. Optional cloud models select excerpt IDs from a short list. Their raw output never renders. A 16-second wait limit, cooldown and local fallback contain provider failures. |
| 8. Database | Unbounded history reads and new connections per query | Paginated history, bounded context, transactional message pairs, indexes and a PostgreSQL connection pool. SQLite is for development. |
| 9. Interface | External scripts and limited user controls | Self-hosted UI, responsive sidebar, progress updates, stop waiting, ask again, copy, voting, account and conversation deletion. Speech input depends on the browser. |
| 10. Quality | No repeatable answer benchmark | Frozen placement facts, source and excerpt checks, unknown questions, database tests, a small concurrent smoke test and CI. |
| 11. Operations | No request-level visibility | Health and readiness endpoints, request IDs, outcome and latency metrics, a saved report and an administrator dashboard. |

The project favors extractive responses. Free-form synthesis and token-by-token model output are disabled. Stopping a request in the browser stops waiting for it. Work already running can still finish and save. Search targets English. Broad multilingual support and OCR are outside the tested scope.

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
