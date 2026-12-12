#!/usr/bin/env python
"""Fetch one URL politely (robots-checked, rate-limited, honest User-Agent) and save the
response body as a test fixture. Used to record the REAL payloads under tests/fixtures/.

    python scripts/fetch_fixture.py OUT_PATH URL [--post JSON] [--max-bytes N]

Prints status, content-type and size. Never retries around a block: a 403/429/challenge
page is saved as-is (it is useful as a "gated" fixture) and reported.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from talent_atlas.http import ClientConfig, HttpError, PoliteClient, RequestsTransport


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("url")
    ap.add_argument("--post", help="JSON body for a POST request")
    ap.add_argument("--accept", default="application/json, text/html;q=0.9, */*;q=0.5")
    ap.add_argument("--max-bytes", type=int, default=0, help="truncate saved body (0 = no limit)")
    args = ap.parse_args()

    transport = RequestsTransport()
    client = PoliteClient(transport, ClientConfig(min_interval_s=2.0, max_retries=0, request_budget=5))
    if not client.allowed_by_robots(args.url):
        print(f"ROBOTS DISALLOW {args.url}")
        return 2
    # one raw exchange so that error bodies (block pages) can be saved too
    headers = {"User-Agent": client.config.user_agent, "Accept": args.accept}
    try:
        resp = transport.send("POST" if args.post else "GET", args.url, headers=headers,
                              json=json.loads(args.post) if args.post else None)
    except (OSError, HttpError) as exc:
        print(f"ERROR {exc}")
        return 1
    body = resp.content[: args.max_bytes] if args.max_bytes else resp.content
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_bytes(body)
    print(f"{resp.status} {resp.headers.get('content-type')} {len(resp.content)} bytes -> {args.out}"
          f"{' (final url ' + resp.url + ')' if resp.url != args.url else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
