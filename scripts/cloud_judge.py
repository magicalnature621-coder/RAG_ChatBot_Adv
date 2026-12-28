"""Copy only the verified Ollama judge layers for private transfer to a Linux host."""

import hashlib
from pathlib import Path
import shutil
from scripts.refresh import ROOT, read


def export(source, dest):
    digest = read(ROOT / "frontend/ragas-sample.json")["update"]["digest"]
    manifest = source / "blobs" / ("sha256-" + digest)
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected Ollama judge")
    data = read(manifest)
    (dest / "blobs").mkdir(parents=True, exist_ok=True)
    for layer in [data["config"], *data["layers"]]:
        algorithm, value = layer["digest"].split(":")
        if algorithm != "sha256" or len(value) != 64 or not value.isalnum():
            raise ValueError("Unexpected layer")
        name = "sha256-" + value
        path = dest / "blobs" / name
        if not path.exists():
            shutil.copyfile(source / "blobs" / name, path)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != value:
                raise ValueError("Invalid local judge layer")
    for folder in ("manifests-v2/ollama.com", "manifests/registry.ollama.ai"):
        target = dest / folder / "library/llama3.2/original"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, target)
    shutil.copyfile(manifest, dest / "blobs" / manifest.name)
    print("Verified local judge", digest[:12])


if __name__ == "__main__":
    export(Path.home() / ".ollama/models", ROOT / ".runtime/cloud-judge")
