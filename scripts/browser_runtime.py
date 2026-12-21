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


def install(url=URL, checksum=SHA512, files=FILES):
    dest = Path("artifacts/runs/browser-runtime")
    with urllib.request.urlopen(url, timeout=90) as response:
        archive = response.read(64 * 1024 * 1024)
    if hashlib.sha512(archive).digest() != base64.b64decode(checksum):
        raise ValueError("Unexpected browser runtime checksum")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
        for name in files:
            (dest / Path(name).name).write_bytes(package.extractfile("package/" + name).read())


if __name__ == "__main__":
    install()
    install("https://registry.npmjs.org/@wllama/wllama/-/wllama-4.1.0.tgz",
            "xth8DsL5/pxqZXf48TiY7Y+kRz/mmpxe8DMwuxeid8Mbzj5NoymuLVk4NpAlHxg2R8eD3bcFJv/IIVqGlF8HxQ==",
            ("esm/index.min.js", "esm/wasm/wllama.wasm", "LICENCE"))
