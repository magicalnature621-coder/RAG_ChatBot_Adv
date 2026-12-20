import math
import time
from collections import Counter
from backend import database as db


def stats():
    cutoff = int(time.time()) - 86400
    with db.transaction() as c:
        events = c.execute(
            "SELECT category,provider,duration,units FROM events WHERE at>=? ORDER BY at DESC LIMIT 10000",
            (cutoff,),
        ).fetchall()
        ratings = c.execute(
            "SELECT COUNT(*) AS total,COALESCE(SUM(helpful),0) AS helpful FROM ratings"
        ).fetchone()
    queries = [x for x in events if x["category"] in ("answer", "refusal", "error")]
    times = sorted(x["duration"] for x in queries)
    return {
        "window": "Last 24 hours, up to 10,000 events",
        "requests": len(queries),
        "outcomes": dict(Counter(x["category"] for x in events)),
        "providers": dict(Counter(x["provider"] for x in queries)),
        "reported_tokens": sum(x["units"] for x in queries),
        "p95_ms": times[math.ceil(len(times) * 0.95) - 1] if times else None,
        "retained_ratings": dict(ratings),
    }
