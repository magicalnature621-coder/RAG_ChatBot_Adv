"""Install pinned local inference assets. Never download code from model repositories."""

from pathlib import Path
import hashlib
import urllib.request
import json

root = Path(__file__).resolve().parents[1] / "models"
for name, repo, rev in [
    (
        "encoder",
        "sentence-transformers/all-MiniLM-L6-v2",
        "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    ),
    (
        "ranker",
        "cross-encoder/ms-marco-MiniLM-L6-v2",
        "233902d25c440f23af6f7d6e94d2946bac0bee0a",
    ),
]:
    root.mkdir(exist_ok=True)
    info = json.load(
        urllib.request.urlopen(
            f"https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true",
            timeout=45,
        )
    )
    for src, ext in [
        ("tokenizer.json", "json"),
        ("onnx/model_quint8_avx2.onnx", "onnx"),
    ]:
        meta = next(x for x in info["siblings"] if x["rfilename"] == src)
        target = root / (name + "." + ext)

        def valid(data):
            if "lfs" in meta:
                return hashlib.sha256(data).hexdigest() == meta["lfs"]["sha256"]
            return (
                hashlib.sha1(
                    b"blob " + str(len(data)).encode() + b"\x00" + data
                ).hexdigest()
                == meta["blobId"]
            )

        if not target.exists() or not valid(target.read_bytes()):
            data = urllib.request.urlopen(
                f"https://huggingface.co/{repo}/resolve/{rev}/{src}", timeout=120
            ).read()
            if not valid(data):
                raise ValueError("Incomplete model download")
            target.write_bytes(data)
        print(name, src, target.stat().st_size)
    (root / (name + ".version")).write_text(rev)
