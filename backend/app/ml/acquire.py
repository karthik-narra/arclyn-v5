"""Fetch only two bounded Defectors v2 members. Never extract archive paths."""
import hashlib
import io
import struct
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "datasets" / "defectors-v2"
URL = "https://zenodo.org/records/7708984/files/defectors.zip"
SIZE = 2223303371
PARTS = {
    "random/val": "aec773cab078b338cafa8377902afbeee0874923508c5220af1916b299b1f24b",
    "time/test": "1f0796f9a1747853d907b7af4df11e8f6350ae8ea4e2d015931a48220edd4fd4",
}


def verified(part):
    path = DATA / (part.replace("/", "-") + ".parquet")
    if path.is_symlink() or path.stat().st_size > 50_000_000 or digest(path.read_bytes()) != PARTS[part]:
        raise ValueError("Unexpected dataset digest")
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(start, length):
    if not (0 < length <= 52_000_000 and 0 <= start <= SIZE - length):
        raise ValueError("invalid range")
    end = start + length - 1
    request = urllib.request.Request(URL, headers={"Range": f"bytes={start}-{end}"})
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(request, timeout=45) as response:
        if (response.url != URL or response.status != 206 or
                response.headers.get("Content-Range") != f"bytes {start}-{end}/{SIZE}"):
            raise ValueError("unexpected archive response")
        body = bytearray()
        deadline = time.monotonic() + 150
        while len(body) < length:
            chunk = response.read(min(length - len(body), 262144))
            if not chunk or time.monotonic() > deadline:
                raise ValueError("incomplete download")
            body.extend(chunk)
        return bytes(body)


def member(info):
    name = info.filename.encode("ascii")
    if (info.compress_type != zipfile.ZIP_DEFLATED or info.flag_bits & 1
            or not 1 <= info.file_size <= 50_000_000 or not 1 <= info.compress_size <= 50_000_000):
        raise ValueError("unsupported archive member")
    block = fetch(SIZE - 4096 + info.header_offset, 30 + len(name) + info.compress_size)
    if (block[:4] != b"PK\x03\x04" or struct.unpack_from("<HH", block, 26) != (len(name), 0)
            or block[30:30 + len(name)] != name):
        raise ValueError("wrong local header")
    inflater = zlib.decompressobj(-15)
    data = inflater.decompress(block[30 + len(name):], info.file_size + 1)
    if (not inflater.eof or inflater.unused_data or len(data) != info.file_size
            or zlib.crc32(data) != info.CRC or data[:4] != b"PAR1" or data[-4:] != b"PAR1"):
        raise ValueError("corrupt member")
    return data


def acquire():
    DATA.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(fetch(SIZE - 4096, 4096))) as archive:
        for part in PARTS:
            info = archive.getinfo(f"line_bug_prediction_splits/{part}.parquet.gzip")
            data = member(info)
            if digest(data) != PARTS[part]:
                raise ValueError("Dataset digest changed")
            print(part, len(data), digest(data), flush=True)
            (DATA / (part.replace("/", "-") + ".parquet")).write_bytes(data)


if __name__ == "__main__":
    acquire()
