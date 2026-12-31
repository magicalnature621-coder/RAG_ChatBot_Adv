"""Browser API. All writes require the application header and same-origin requests."""

import asyncio
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ConfigDict
from backend import database as db, auth, monitor
from backend.rag.pipeline import RAGPipeline
from backend.tracing import monitor as traces

ROOT = Path(__file__).resolve().parents[1]
origin = os.environ.get("APP_ORIGIN", os.getenv("RENDER_EXTERNAL_URL", "")).rstrip("/")
if auth.PROD and (not db.USE_POSTGRES or not origin.startswith("https://")):
    raise RuntimeError("Production requires PostgreSQL and an HTTPS APP_ORIGIN")
preview = not auth.PROD and os.getenv("CAMPUSBOT_LOCAL_PREVIEW") == "1"
cloud = auth.PROD and os.getenv("CAMPUSBOT_CLOUD_RELEASE") == "1"
hot_reload = (
    cloud or preview or (auth.PROD and os.getenv("CAMPUSBOT_HOT_RELOAD") == "1")
)
if hot_reload:
    from backend import releases

if cloud:
    # Bind the HTTP port before waiting for Neon and the ONNX models.
    pipeline = None
else:
    db.init_db()
    pipeline = RAGPipeline()
    if hot_reload and auth.PROD and not releases.ACTIVE.exists():
        raise RuntimeError("Mount a verified runtime seed for production hot reload")
    if hot_reload:
        pipeline = releases.refresh(pipeline)
if auth.PROD and pipeline is not None and not pipeline.vector_store.semantic:
    raise RuntimeError("Install verified search models before serving")
slots = threading.BoundedSemaphore(1 if cloud else 5)
waiting = threading.BoundedSemaphore(7)
queue_order = asyncio.Lock()


async def reserve_answer():
    if not cloud:
        return slots.acquire(False)
    if not queue_order.locked() and slots.acquire(False):
        return True
    if not waiting.acquire(False):
        return False
    try:
        # Only the head of the line polls. The worker owns its slot until done.
        async with asyncio.timeout(5):
            async with queue_order:
                while not slots.acquire(False):
                    await asyncio.sleep(0.05)
                return True
    except TimeoutError:
        return False
    finally:
        waiting.release()


log = logging.getLogger("uvicorn.error")
cloud_lock = threading.Lock()
cloud_deadline = 0


def check_cloud():
    # Check on traffic so an idle service can sleep.
    from backend import cloud_release
    from psycopg import OperationalError

    global pipeline, cloud_deadline
    with cloud_lock:
        if time.monotonic() < cloud_deadline:
            if pipeline is None:
                raise RuntimeError("Knowledge startup pending")
            return
        if pipeline is not None:
            cloud_deadline = time.monotonic() + 60
            pipeline = cloud_release.fetch(pipeline)
            return
        for attempt in range(3):
            try:
                db.init_db()
                pipeline = cloud_release.fetch()
                cloud_deadline = time.monotonic() + 60
                return
            except Exception as exc:
                if isinstance(exc, OperationalError) and attempt < 2:
                    time.sleep(2**attempt)
                    continue
                cloud_deadline = time.monotonic() + 5
                raise


@asynccontextmanager
async def lifespan(app):
    traces.start()

    async def maintenance():
        if cloud:
            try:
                await run_in_threadpool(check_cloud)
            except Exception as exc:
                log.error("Knowledge startup failed: %s", type(exc).__name__)
        while True:
            try:
                await run_in_threadpool(db.retention)
            except Exception:
                log.error("maintenance failed")
            await asyncio.sleep(3600)

    async def watch():
        global pipeline
        while True:
            await asyncio.sleep(2)
            try:
                pipeline = await run_in_threadpool(releases.refresh, pipeline)
            except Exception:
                log.error("Knowledge reload failed")

    watcher = asyncio.create_task(watch()) if hot_reload and not cloud else None
    job = asyncio.create_task(maintenance())
    try:
        yield
    finally:
        if watcher:
            watcher.cancel()
        job.cancel()
        traces.close()


app = FastAPI(
    title="CampusBot",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
hosts = (
    [origin.split("//")[-1].split(":")[0]]
    if auth.PROD
    else ["127.0.0.1", "localhost", "testserver"]
)
if cloud and os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
    # Amplify forwards the request to our exact Function URL. The local
    # adapter also probes the container before accepting requests.
    hosts.extend(["127.0.0.1", "localhost"])
    if os.getenv("CAMPUSBOT_LAMBDA_HOST"):
        hosts.append(os.environ["CAMPUSBOT_LAMBDA_HOST"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)


@app.exception_handler(RequestValidationError)
async def invalid(request, err):
    return JSONResponse({"detail": "Check the length and format of your input."}, 422)


@app.middleware("http")
async def guard(request: Request, call_next):
    ref = uuid.uuid4().hex
    request.state.ref = ref
    h = request.headers
    response = None
    try:
        if cloud and request.url.path.startswith(("/api/", "/readyz")):
            try:
                await run_in_threadpool(check_cloud)
            except Exception:
                if pipeline is None:
                    raise
                log.error("Cloud update failed, retaining verified release")
        if request.method not in ("GET", "HEAD"):
            allowed = {origin} if auth.PROD else {str(request.base_url).rstrip("/")}
            if h.get("x-campus-request") != "1" or (
                h.get("origin") and h["origin"] not in allowed
            ):
                response = JSONResponse({"detail": "Same-origin requests only."}, 403)
            elif (
                not h.get("content-length", "0").isdigit()
                or int(h.get("content-length", "0")) > 12000
                or h.get("transfer-encoding")
            ):
                response = JSONResponse({"detail": "Request too large."}, 413)
            else:
                addr = request.client.host if request.client else "local"
                login = request.url.path.startswith("/api/auth/")
                if not await run_in_threadpool(
                    db.spend, "ip:" + addr + str(login), 60, 24 if login else 90
                ):
                    response = JSONResponse(
                        {"detail": "Please wait a minute before trying again."}, 429
                    )
        if response is None:
            response = await call_next(request)
    except Exception as exc:
        log.error("request_id=%s failure=%s", ref, type(exc).__name__)
        response = JSONResponse(
            {"detail": "Service temporarily unavailable.", "ref": ref}, 503
        )
    response.headers.update(
        {
            "X-Request-ID": ref,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'",
        }
    )
    if auth.PROD:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class Message(Input):
    content: str = Field(min_length=1, max_length=1200)


class Vote(Input):
    helpful: bool


class Session(Input):
    title: str = Field(default="New chat", max_length=80)


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def ready():
    if not db.row("SELECT 1 AS alive") or not pipeline.vector_store.chunks:
        raise HTTPException(503)
    return {
        "status": "ready",
        "version": pipeline.vector_store.version,
        "release": getattr(pipeline, "release", "original"),
    }


@app.get("/api/refresh")
def refresh_status(request: Request):
    if auth.PROD and hot_reload:
        auth.admin(request)
    elif not preview or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(404)
    return releases.monitor(pipeline)


@app.get("/api/status")
def status():
    return {**pipeline.stats(), "local_tracing": traces.active}


@app.post("/api/auth/register")
def register(body: Credentials, response: Response):
    return auth.register_user(response, body.username, body.password)


@app.post("/api/auth/guest")
def guest(response: Response):
    return auth.guest(response)


@app.post("/api/auth/login")
def login(body: Credentials, response: Response):
    if not db.spend("login:" + body.username.strip().lower(), 300, 10):
        raise HTTPException(429, "Wait five minutes before signing in again.")
    return auth.authenticate_user(response, body.username, body.password)


app.post("/api/auth/logout")(auth.logout)


@app.get("/api/auth/me")
def who(user=Depends(auth.get_current_user)):
    return {"user": user}


@app.delete("/api/account")
def remove(request: Request, response: Response, user=Depends(auth.get_current_user)):
    db.execute("DELETE FROM users WHERE id=?", user["id"])
    return auth.logout(request, response)


@app.get("/api/admin/metrics")
def metrics(user=Depends(auth.admin)):
    db.record(uuid.uuid4().hex, "admin.metrics", provider=str(user["id"]))
    return {**monitor.stats(), "index": pipeline.stats()}


@app.get("/api/sessions")
def sessions(
    user=Depends(auth.get_current_user), offset: int = Query(0, ge=0, le=100000)
):
    return {"sessions": db.get_user_sessions(user["id"], offset)}


@app.post("/api/sessions")
def create(body: Session, user=Depends(auth.get_current_user)):
    if not db.spend("new:" + str(user["id"]), 86400, 100):
        raise HTTPException(429, "Daily conversation limit reached.")
    return {"session": db.create_session(str(uuid.uuid4()), user["id"], body.title)}


def owned(session_id: str, user=Depends(auth.get_current_user)):
    session = db.get_session_by_id(session_id)
    if not session or session["user_id"] != user["id"]:
        raise HTTPException(404, "Chat not found.")
    return session


@app.get("/api/sessions/{session_id}")
def history(chat=Depends(owned), offset: int = Query(0, ge=0, le=100000)):
    return {
        "session": chat,
        "messages": traces.annotate(db.get_session_messages(chat["id"], 50, offset)),
    }


@app.delete("/api/sessions/{session_id}")
def delete(chat=Depends(owned)):
    db.delete_session(chat["id"], chat["user_id"])
    return {"status": "deleted"}


@app.post("/api/ratings/{message_id}")
def rate(message_id: str, body: Vote, user=Depends(auth.get_current_user)):
    ok = db.row(
        """SELECT m.id FROM messages m JOIN sessions s ON m.session_id=s.id
        WHERE m.id=? AND s.user_id=? AND m.role='assistant'""",
        message_id,
        user["id"],
    )
    if not ok:
        raise HTTPException(404, "Answer not found.")
    db.execute(
        "INSERT INTO ratings VALUES (?,?) ON CONFLICT(message_id) DO UPDATE SET helpful=excluded.helpful",
        message_id,
        int(body.helpful),
    )
    traces.feedback(message_id, body.helpful)
    return {"status": "saved"}


def record_event(*args):
    try:
        db.record(*args)
    except Exception as exc:
        log.warning("Event logging unavailable: %s", type(exc).__name__)


def answer(ref, chat, question):
    start = time.monotonic()
    sid = chat["id"]
    active = pipeline
    try:
        with traces.question(ref, sid, question, active.vector_store.version) as trace:
            previous = db.get_session_messages(sid, 8)
            result = active.query(question, history=previous)
            if trace is not None:
                trace.update(result=result, end=time.perf_counter_ns())
            msg = dict(
                id=str(uuid.uuid4()),
                role="assistant",
                content=result["answer"],
                sources=result["sources"],
            )
            with db.transaction() as c:
                # Serialize writers to this session. Windows wall-clock timestamps can tie.
                c.execute(
                    "UPDATE sessions SET updated_at=? WHERE id=?", (db._now(), sid)
                )
                last = c.execute(
                    "SELECT COALESCE(MAX(ordinal),0) AS last_pos FROM messages WHERE session_id=?",
                    (sid,),
                ).fetchone()["last_pos"]
                for item in [
                    dict(
                        id=str(uuid.uuid4()), role="user", content=question, sources=[]
                    ),
                    msg,
                ]:
                    last += 1
                    c.execute(
                        "INSERT INTO messages(id,session_id,role,content,sources_json,created_at,ordinal) VALUES (?,?,?,?,?,?,?)",
                        (
                            item["id"],
                            sid,
                            item["role"],
                            item["content"],
                            json.dumps(item["sources"]),
                            db._now(),
                            last,
                        ),
                    )
                if last == 2:
                    c.execute(
                        "UPDATE sessions SET title=? WHERE id=?", (question[:60], sid)
                    )
            if trace is not None:
                trace["message"] = msg["id"]
                msg["trace_id"] = ref
        elapsed = round((time.monotonic() - start) * 1000)
        category = "refusal" if result["refused"] else "answer"
        record_event(ref, category, elapsed, result["provider"], result["tokens"])
        log.info(
            "request_id=%s result=%s elapsed_ms=%s provider=%s",
            ref,
            category,
            elapsed,
            result["provider"],
        )
        return {
            "message": msg,
            "sources": msg["sources"],
            "provider": result["provider"],
            "ref": ref,
        }
    except Exception as exc:
        log.error("request_id=%s error=%s", ref, type(exc).__name__)
        record_event(ref, "error", round((time.monotonic() - start) * 1000))
        raise HTTPException(503, "Answer unavailable. Please try again.") from None
    finally:
        slots.release()


@app.post("/api/sessions/{session_id}/message")
async def post(request: Request, body: Message, chat=Depends(owned)):
    q = body.content.strip()
    if not q:
        raise HTTPException(400, "Enter a question.")
    uid = str(chat["user_id"])
    if not await reserve_answer():
        raise HTTPException(
            503, "Busy. Please try again shortly.", headers={"Retry-After": "2"}
        )
    submitted = False
    try:
        if not await run_in_threadpool(
            db.spend, "minute:" + uid, 60, 15
        ) or not await run_in_threadpool(db.spend, "day:" + uid, 86400, 150):
            raise HTTPException(429, "Question limit reached. Try again later.")
        task = asyncio.get_running_loop().run_in_executor(
            None, answer, request.state.ref, chat, q
        )
        submitted = True
    finally:
        # Once submitted, answer() releases capacity even if the client leaves.
        if not submitted:
            slots.release()
    if "application/x-ndjson" not in request.headers.get("accept", ""):
        return await asyncio.shield(task)

    async def stream():
        yield '{"progress":"Searching the institute sources…"}\n'
        try:
            result = await asyncio.shield(task)
            yield json.dumps(result) + "\n"
        except Exception:
            yield '{"detail":"Could not finish the answer."}\n'

    return StreamingResponse(stream(), media_type="application/x-ndjson")


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
