"""Pinned ONNX models, local execution. No runtime downloads."""

from pathlib import Path
import numpy as np
import os
import hashlib
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"


def available():
    return all(
        (MODELS / f"{model}.{ext}").is_file()
        for model in ("encoder", "ranker")
        for ext in ("json", "onnx", "version")
    )


class Network:
    def __init__(self, name):
        from tokenizers import Tokenizer
        import onnxruntime as ort

        self.tokenizer = Tokenizer.from_file(str(MODELS / f"{name}.json"))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=256 if name == "encoder" else 384)
        options = ort.SessionOptions()
        if os.getenv("CAMPUSBOT_CLOUD_RELEASE") == "1":
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.model = ort.InferenceSession(
            str(MODELS / f"{name}.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.version = (MODELS / f"{name}.version").read_text().strip()

    def predict(self, texts):
        items = self.tokenizer.encode_batch(texts)
        inputs = {
            k: np.asarray([getattr(x, v) for x in items], dtype=np.int64)
            for k, v in [
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            ]
        }
        outputs = self.model.run(None, inputs)[0]
        if outputs.ndim == 2:
            return outputs[:, 0]
        mask = inputs["attention_mask"][:, :, None].astype("float32")
        mean = (outputs * mask).sum(1) / mask.sum(1).clip(1)
        return mean / np.linalg.norm(mean, axis=1, keepdims=True).clip(1e-9)


@lru_cache(maxsize=2)
def net(name):
    return Network(name)


def cache_path(texts):
    key = hashlib.sha256(
        (net("encoder").version + "\n" + "\0".join(texts)).encode()
    ).hexdigest()
    return ROOT / ".runtime" / (key + ".npy")


def matrix(texts, previous=None):
    model = net("encoder")
    path = cache_path(texts)
    if path.exists():
        try:
            vectors = np.load(path, allow_pickle=False)
            if vectors.shape == (len(texts), 384) and np.isfinite(vectors).all():
                return vectors
        except (ValueError, OSError, EOFError):
            pass
    # Only reuse vectors from the same pinned encoder. Preserve document order.
    known = dict(zip(previous, matrix(previous))) if previous else {}
    missing = list(dict.fromkeys(t for t in texts if t not in known))
    for i in range(0, len(missing), 12):
        batch = missing[i : i + 12]
        known.update(zip(batch, model.predict(batch), strict=True))
    vectors = np.vstack([known[t] for t in texts])
    if vectors.shape != (len(texts), 384) or not np.isfinite(vectors).all():
        raise ValueError("Invalid embeddings")
    try:
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp.npy")
        np.save(tmp, vectors, allow_pickle=False)
        tmp.replace(path)
    except OSError:
        pass
    return vectors
