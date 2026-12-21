"""Stage only the pinned browser runtime. No package scripts, secrets or model weights."""
import base64
import hashlib
import io
from pathlib import Path
import tarfile
import urllib.request

URL = "https://registry.npmjs.org/@huggingface/transformers/-/transformers-3.8.1.tgz"
SHA512 = "tsTk4zVjImqdqjS8/AOZg2yNLd1z9S5v+7oUPpXaasDRwEDhB+xnglK1k5cad26lL5/ZIaeREgWWy0bs9y9pPA=="
FILES = ("dist/transformers.min.js", "dist/ort-wasm-simd-threaded.jsep.mjs",
         "dist/ort-wasm-simd-threaded.jsep.wasm", "LICENSE")


def install():
    dest = Path("artifacts/runs/browser-runtime")
    with urllib.request.urlopen(URL, timeout=90) as response:
        archive = response.read(64 * 1024 * 1024)
    if hashlib.sha512(archive).digest() != base64.b64decode(SHA512):
        raise ValueError("Unexpected browser runtime checksum")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
        for name in FILES:
            (dest / Path(name).name).write_bytes(package.extractfile("package/" + name).read())


if __name__ == "__main__":
    install()
