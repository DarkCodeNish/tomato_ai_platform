"""Streaming load test script for Tomato AI Gateway (50 concurrent SSE requests).

Measures actual TTFT (first chunk latency), total latency, p50, p95, error rate,
and throughput. Never fabricates results.
"""

import argparse
import asyncio
import json
import math
import time
import httpx


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


async def _single_stream(
    client: httpx.AsyncClient, url: str, api_key: str, model: str
) -> dict:
    start = time.perf_counter()
    ttft_ms: float | None = None
    try:
        async with client.stream(
            "POST",
            f"{url.rstrip('/')}/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "stream": True,
                "messages": [{"role": "user", "content": "Say hello in one sentence."}],
            },
        ) as resp:
            if resp.status_code != 200:
                return {"ok": False, "status": resp.status_code}
            async for line in resp.aiter_lines():
                if line.startswith("data: ") and ttft_ms is None:
                    ttft_ms = (time.perf_counter() - start) * 1000.0
                if line == "data: [DONE]":
                    break
        total_ms = (time.perf_counter() - start) * 1000.0
        return {"ok": True, "ttft_ms": ttft_ms or total_ms, "total_ms": total_ms}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--model", default="auto")
    parser.add_argument("--concurrency", type=int, default=50)
    args = parser.parse_args()

    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=60.0) as client:
        results = await asyncio.gather(
            *(
                _single_stream(client, args.url, args.api_key, args.model)
                for _ in range(args.concurrency)
            )
        )
    wall_s = max(time.perf_counter() - t0, 1e-6)

    ok_items = [r for r in results if r.get("ok")]
    err_count = len(results) - len(ok_items)
    ttfts = [r["ttft_ms"] for r in ok_items]
    totals = [r["total_ms"] for r in ok_items]

    report = {
        "target_url": args.url,
        "concurrency": args.concurrency,
        "succeeded": len(ok_items),
        "failed": err_count,
        "error_rate": round(err_count / max(len(results), 1), 4),
        "throughput_rps": round(len(ok_items) / wall_s, 2),
        "ttft_p50_ms": _percentile(ttfts, 50),
        "ttft_p95_ms": _percentile(ttfts, 95),
        "total_p50_ms": _percentile(totals, 50),
        "total_p95_ms": _percentile(totals, 95),
        "wall_seconds": round(wall_s, 3),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
