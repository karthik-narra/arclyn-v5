"""Local sparse concept features and optional pretrained dense embeddings."""
from collections import Counter
import math
import os
import re
from typing import Protocol

import httpx

from .chunks import digest


class Offline(Exception):
    """A configured loopback model is unavailable."""


def endpoint(port):
    number = int(port)
    if not 1024 <= number <= 65535:
        raise Offline
    return f"http://127.0.0.1:{number}/v1"


STOP = set("a an and are as at by can could do does for from how i if in is it me of on or should "
           "the this to what when where which who with would you file files function functions "
           "code project repository module modules explain show find implemented".split())
GROUPS = ["auth login authenticate authentication signin identity credentials",
          "save persist storage store writes database saved persisted persistence",
          "remove delete deletes erase discard", "event events notify emit publish notification",
          "price prices cost pricing fee charge charges", "ship shipping delivery freight postage",
          "tests test verify testing assertion assert", "error errors exception raise invalid fails",
          "load read reads open fetch retrieve", "cancel revoke cancellation",
          "create make build construct generate", "log logging logger record",
          "request endpoint route api handler", "customer user client", "discount coupon rebate"]
ALIASES = {v: g.split()[0] for g in GROUPS for v in g.split()}


def words(text):
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return [w for w in re.findall(r"[^\W_]+", split.casefold()) if len(w) > 1 and w not in STOP]


class Provider(Protocol):
    name: str

    def encode(self, texts: list[str], query: bool = False) -> list[dict | list]: ...


class Concepts:
    name = "concepts-v1"

    def encode(self, texts, query=False):
        results = []
        for text in texts:
            counts = Counter(ALIASES.get(w, w) for w in words(text))
            norm = math.sqrt(sum(counts.values())) or 1
            results.append({w: math.sqrt(n)/norm for w, n in counts.items()})
        return results


class BGE:
    name = "bge-small-en-v1.5-f16"
    _client = None

    def encode(self, texts, query=False):
        from .provider import processing
        with processing("bge"):
            return self._encode(texts,query)

    def _encode(self,texts,query):
        prefix = "Represent this sentence for searching relevant passages: " if query else ""
        vectors = []
        try:
            from .provider import LOOPBACK_CONTEXT
            url = endpoint(os.getenv("CODEGRAPH_EMBED_PORT", "18081"))
            if self._client is None:
                self._client = httpx.Client(timeout=20, trust_env=False, verify=LOOPBACK_CONTEXT)
            if texts:
                health = self._client.get(url + "/models")
                health.raise_for_status()
                if not any(m["id"] == "bge" for m in health.json()["data"]):
                    raise Offline
                for i in range(0, len(texts), 4):
                    batch = [prefix + s.encode()[:380].decode(errors="ignore") for s in texts[i:i+4]]
                    res = self._client.post(url + "/embeddings", json={"input": batch, "model": "bge"})
                    res.raise_for_status()
                    data = sorted(res.json()["data"], key=lambda d: d["index"])
                    if [d["index"] for d in data] != list(range(len(batch))):
                        raise Offline
                    for row in data:
                        values = row["embedding"]
                        if len(values) != 384 or not all(math.isfinite(v) for v in values):
                            raise Offline
                        norm = math.hypot(*values)
                        if not norm or not math.isfinite(norm):
                            raise Offline
                        vectors.append([round(v/norm, 7) for v in values])
        except (ValueError, LookupError, TypeError, httpx.HTTPError):
            raise Offline from None
        return vectors


PROVIDERS = {p.name: p for p in (Concepts(), BGE())}


def cosine(a, b):
    if isinstance(a, dict):
        return sum(x*b.get(k, 0) for k, x in a.items())
    return sum(x*y for x, y in zip(a, b))


def embed(parts, provider: Provider, previous=None):
    old = previous["vectors"] if previous and previous["provider"] == provider.name else {}
    vectors, missing = {}, {}
    for p in parts:
        text = p["symbol"] + "\n" + p["text"]
        key = p["vector"] = digest(text)
        if key in old:
            vectors[key] = old[key]
        else:
            missing[key] = text
    reused = len(vectors)
    if missing:
        vectors.update(zip(missing, provider.encode(list(missing.values())), strict=True))
    return vectors, reused
