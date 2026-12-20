"""Run real CPU inference on the public fixture. Starts and stops only its own child."""
import asyncio
import json
import sys
import time

from benchmark import CASES, Concepts, fixture, loc, retrieve, store
from local_models import launch
from backend.app.assistant.provider import generate, providers


async def evaluate(name):
    report, parts = fixture()
    index = store.build(report, parts, Concepts())
    backend = providers()[name]
    records = []
    process = launch(name)
    try:
        for _ in range(30):
            if process.poll() is not None:
                raise RuntimeError("Server exited")
            if await backend.available():
                break
            await asyncio.sleep(1)
        else:
            raise RuntimeError("Server unavailable")
        for kind, question, expected, reference in CASES:
            start = time.perf_counter()
            result = retrieve(index, question)
            text = "".join([piece async for piece in generate(backend, question, result)])
            records.append(dict(question=question, reference=reference, status=result["status"],
                                sources=[loc(p) for p in result["evidence"]], answer=text,
                                seconds=round(time.perf_counter()-start, 3)))
        return records
    finally:
        process.terminate()
        process.wait()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(evaluate(sys.argv[1])), indent=2))
