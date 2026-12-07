"""Bounded concurrent HTTP traffic. Reports real results; exits nonzero on errors."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen


def generate(url, seconds, concurrency):
    deadline = time.monotonic() + seconds

    def worker(_index):
        successes, failures, elapsed = 0, 0, 0.0
        while time.monotonic() < deadline:
            start = time.monotonic()
            try:
                with urlopen(url, timeout=5) as response:
                    response.read()
                    if response.status != 200:
                        raise ValueError("Unexpected HTTP status")
                successes += 1
            except Exception:
                failures += 1
            elapsed += time.monotonic() - start
        return successes, failures, elapsed

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(worker, range(concurrency)))
    duration = time.monotonic() - started
    ok = sum(row[0] for row in results)
    errors = sum(row[1] for row in results)
    return {
        "url": url,
        "duration_seconds": round(duration, 2),
        "concurrency": concurrency,
        "successful_requests": ok,
        "failed_requests": errors,
        "requests_per_second": round(ok / duration, 2),
        "mean_latency_ms": round(1000 * sum(row[2] for row in results) / max(ok + errors, 1), 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://flask:5000/")
    parser.add_argument("--seconds", type=int, default=480)
    parser.add_argument("--concurrency", type=int, default=64)
    args = parser.parse_args()
    if args.seconds < 1 or args.concurrency < 1:
        parser.error("seconds and concurrency must be positive")
    result = generate(args.url, args.seconds, args.concurrency)
    print(json.dumps(result, indent=2), flush=True)
    raise SystemExit(0 if result["successful_requests"] and not result["failed_requests"] else 1)
