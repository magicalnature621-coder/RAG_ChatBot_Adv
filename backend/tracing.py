"""Local-only Langfuse OTLP exporter with a persistent, expiring delivery queue."""

import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager, closing
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path

import httpx
from dotenv import dotenv_values

BASE = "http://127.0.0.1:3000"
STATE = Path(__file__).resolve().parents[1] / ".runtime"
log = logging.getLogger("uvicorn.error")
_current = ContextVar("campus_trace", default=None)
_SECRET = re.compile(
    r"(?i)(?:\b(?:password|passcode|otp|secret|api[ _-]?key|bearer|authorization|private key)\b|(?:gsk_|sk-|ghp_|eyJ)[a-zA-Z0-9_.-]{8,})"
)
_EMAIL = re.compile(r"(?i)[\w.+-]+@[\w.-]+\.\w+")
_PHONE = re.compile(r"(?<!\d)\+?(?:\d[() .-]*){9,}\d(?!\d)")


def mask(value):
    if isinstance(value, str):
        if _SECRET.search(value):
            return "[sensitive content withheld]"
        value = re.sub(
            r"(?im)^(\s*(?:phone|email)\s*·\s*)(?!Not listed).*", r"\1[hidden]", value
        )
        return _PHONE.sub("[number hidden]", _EMAIL.sub("[email hidden]", value))
    if isinstance(value, list):
        return [mask(x) for x in value]
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    return value


def retrieved(route, query=None, hits=None):
    """Capture the boundary between lookup and selection/formatting in the request thread."""
    state = _current.get()
    if state is None:
        return
    state["route"] = route
    state["boundary"] = time.perf_counter_ns()
    if query:
        state["query"] = query
    if hits is None:
        state.pop("hits", None)
    else:
        state["hits"] = [
            {
                k: h[k]
                for k in (
                    "title",
                    "source_url",
                    "url",
                    "chunk_id",
                    "text",
                    "snippet",
                    "score",
                    "cosine_score",
                    "rerank",
                    "coverage",
                    "matched",
                )
                if k in h
            }
            for h in hits
        ]


def attr(k, v):
    return {
        "key": k,
        "value": {
            "stringValue": v
            if isinstance(v, str)
            else json.dumps(v, ensure_ascii=False, default=str)
        },
    }


def payload(state):
    result = state.get("result") or {}
    selected = result.get("sources", [])
    route = state["route"]
    candidates = state.get("hits", selected)
    outcome = (
        "error"
        if state.get("error")
        else "refusal"
        if result.get("refused")
        else "answer"
    )
    provider = result.get("provider", "unavailable")
    answer = result.get("answer", "No answer generated")
    trace_id = state["id"]
    root = trace_id[:16]
    begin = state["start"]
    boundary = state["boundary"]
    end = max(state["end"], boundary + 1)
    query = state["question"]

    def span(name, kind, span_id, first, last, inputs, outputs, meta):
        attrs = {
            "langfuse.trace.name": "CampusBot question",
            "langfuse.environment": "local",
            "session.id": state["session"],
            "langfuse.observation.type": kind,
            "langfuse.observation.input": json.dumps(
                mask(inputs), ensure_ascii=False, default=str
            ),
            "langfuse.observation.output": json.dumps(
                mask(outputs), ensure_ascii=False, default=str
            ),
            "langfuse.observation.level": "ERROR"
            if outcome == "error"
            else "WARNING"
            if outcome == "refusal"
            else "DEFAULT",
        }
        for k, v in {
            "route": route,
            "outcome": outcome,
            "provider": provider,
            "snapshot": state["version"],
            "duration_ms": round((last - first) / 1000000, 3),
            **meta,
        }.items():
            attrs["langfuse.observation.metadata." + k] = str(v)
        if kind == "generation":
            if result.get("tokens"):
                attrs["langfuse.observation.usage_details"] = {
                    "total": int(result["tokens"])
                }
            if provider in {"openai", "gemini", "groq"}:
                from backend.rag.llm import MODELS

                attrs["langfuse.observation.model.name"] = os.environ.get(
                    provider.upper() + "_MODEL", MODELS[provider]
                )

        def stamp(t):
            return str(state["wall"] + t - begin)

        data = dict(
            traceId=trace_id,
            spanId=span_id,
            name=name,
            kind=1,
            startTimeUnixNano=stamp(first),
            endTimeUnixNano=stamp(last),
            attributes=[attr(k, v) for k, v in attrs.items()],
            status={"code": 2 if outcome == "error" else 1},
        )
        if span_id != root:
            data["parentSpanId"] = root
        return data

    rows = [
        span(
            "CampusBot question",
            "chain",
            root,
            begin,
            end,
            query,
            answer,
            {
                "citations": len(selected),
                "request_id": trace_id,
                "error_type": state.get("error", ""),
            },
        ),
        span(
            "Retrieval",
            "retriever",
            state["search_id"],
            begin,
            boundary,
            {"question": query, "resolved_query": state.get("query", query)},
            {"candidates": candidates, "cited_evidence": selected},
            {"candidate_count": len(candidates), "citation_count": len(selected)},
        ),
        span(
            "Generation",
            "generation",
            state["answer_id"],
            boundary,
            end,
            {"question": query, "sources": result.get("generation_sources", selected)},
            answer,
            {
                "reported_tokens": result.get("tokens", 0),
                "fallback_reason": result.get("fallback_reason", ""),
                "method": result.get("method", "evidence selection and extraction")
                if provider in {"openai", "groq", "gemini"}
                else "local response assembly",
            },
        ),
    ]
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [attr("service.name", "campusbot")]},
                "scopeSpans": [{"scope": {"name": "campusbot.local"}, "spans": rows}],
            }
        ]
    }


class LocalMonitor:
    def __init__(self, path=STATE):
        self.path = path
        self.active = False
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.last_error = None

    @contextmanager
    def connection(self):
        with (
            closing(
                sqlite3.connect(self.path / "langfuse-queue.sqlite", timeout=0.3)
            ) as conn,
            conn,
        ):
            yield conn

    def start(self):
        config = self.path / "tracing.env"
        if (
            os.getenv("CAMPUSBOT_LOCAL_PREVIEW") != "1"
            or os.getenv("APP_ENV", "").lower() in {"test", "production"}
            or not config.is_file()
        ):
            return
        try:
            keys = dotenv_values(config, interpolate=False)
            self.auth = (keys["LF_PUBLIC"], keys["LF_SECRET"])
            with self.connection() as conn:
                conn.executescript("""
                  CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,created INTEGER,data TEXT);
                  CREATE TABLE IF NOT EXISTS links(message TEXT PRIMARY KEY,trace TEXT,created INTEGER);
                """)
            self.stop.clear()
            self.thread = threading.Thread(
                target=self.worker, name="langfuse-local", daemon=True
            )
            self.thread.start()
            self.active = True
        except Exception as exc:
            log.warning("Langfuse unavailable: %s", type(exc).__name__)

    def close(self):
        self.active = False
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(2)

    @contextmanager
    def question(self, ref, session, question, version):
        if not self.active:
            yield None
            return
        now = time.perf_counter_ns()
        state = dict(
            id=ref,
            wall=time.time_ns(),
            start=now,
            boundary=now,
            question=question,
            route="routing",
            search_id=uuid.uuid4().hex[:16],
            answer_id=uuid.uuid4().hex[:16],
            session=sha256(session.encode()).hexdigest()[:24],
            version=version,
        )
        token = _current.set(state)
        try:
            yield state
        except Exception as exc:
            state["error"] = type(exc).__name__
            raise
        finally:
            _current.reset(token)
            try:
                state.setdefault("end", time.perf_counter_ns())
                self.enqueue(ref, "trace", payload(state), state.get("message"))
            except Exception as exc:
                log.warning("Langfuse capture failed: %s", type(exc).__name__)

    def enqueue(self, key, kind, data, message=None):
        now = int(time.time())
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO jobs VALUES (?,?,?,?)",
                (key, kind, now, json.dumps(data, ensure_ascii=False, default=str)),
            )
            if message:
                conn.execute(
                    "INSERT OR REPLACE INTO links VALUES (?,?,?)", (message, key, now)
                )
        self.wake.set()

    def annotate(self, messages):
        if not self.active or not messages:
            return messages
        try:
            with self.connection() as conn:
                values = [x["id"] for x in messages]
                ids = dict(
                    conn.execute(
                        "SELECT message,trace FROM links WHERE created>? AND message IN ("
                        + ",".join("?" for _ in values)
                        + ")",
                        [time.time() - 2592000, *values],
                    )
                )
            for x in messages:
                if x["id"] in ids:
                    x["trace_id"] = ids[x["id"]]
        except sqlite3.Error:
            log.warning("Langfuse link lookup unavailable")
        return messages

    def feedback(self, message, helpful):
        if not self.active:
            return
        try:
            trace = self.annotate([{"id": message}])[0].get("trace_id")
            if trace:
                body = dict(
                    id=message,
                    traceId=trace,
                    name="helpful",
                    value=int(helpful),
                    dataType="BOOLEAN",
                    environment="local",
                )
                self.enqueue("vote-" + message, "score", body)
        except Exception as exc:
            log.warning("Langfuse rating unavailable: %s", type(exc).__name__)

    def deliver(self, client):
        with self.connection() as conn:
            conn.execute("DELETE FROM jobs WHERE created<?", (time.time() - 86400,))
            conn.execute("DELETE FROM links WHERE created<?", (time.time() - 2592000,))
            job = conn.execute(
                "SELECT id,kind,data FROM jobs ORDER BY rowid LIMIT 1"
            ).fetchone()
        if not job:
            return False
        key, kind, body = job
        url = "/api/public/otel/v1/traces" if kind == "trace" else "/api/public/scores"
        response = client.post(
            url,
            content=body.encode(),
            headers={
                "Content-Type": "application/json",
                "x-langfuse-ingestion-version": "4",
            },
        )
        # Permanently invalid telemetry must not block every later question.
        if response.status_code in (400, 413, 422):
            log.warning(
                "Langfuse rejected one %s payload: HTTP %s", kind, response.status_code
            )
            with self.connection() as conn:
                conn.execute("DELETE FROM jobs WHERE id=? AND data=?", (key, body))
                if kind == "trace":
                    conn.execute("DELETE FROM links WHERE trace=?", (key,))
            return True
        response.raise_for_status()
        if (
            kind == "trace"
            and response.content
            and int(response.json().get("partialSuccess", {}).get("rejectedSpans", 0))
        ):
            log.warning("Langfuse reported a partial trace, inspect local logs")
        with self.connection() as conn:
            conn.execute("DELETE FROM jobs WHERE id=? AND data=?", (key, body))
        return True

    def worker(self):
        delay = 1
        with httpx.Client(
            base_url=BASE,
            auth=self.auth,
            trust_env=False,
            timeout=5,
            follow_redirects=False,
        ) as client:
            while not self.stop.is_set():
                try:
                    self.wake.clear()
                    if self.deliver(client):
                        self.last_error = None
                        delay = 1
                        continue
                    self.wake.wait(60)
                except Exception as exc:
                    reason = (
                        str(exc.response.status_code)
                        if isinstance(exc, httpx.HTTPStatusError)
                        else type(exc).__name__
                    )
                    if self.last_error != reason:
                        log.warning("Langfuse queued for retry: %s", reason)
                    self.last_error = reason
                    self.stop.wait(delay)
                    delay = min(delay * 2, 30)


monitor = LocalMonitor()
