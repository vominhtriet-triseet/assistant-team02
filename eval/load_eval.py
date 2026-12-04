"""Burst test: N requests released at the same instant, then status codes and latency.

    python eval/load_eval.py local  [N]   # starts its own server (rules path, temp DB) and fires N chats
    python eval/load_eval.py public [N]   # assistant.triseet.site: N x page, N x health, N x chat, then 8 AI chats

Every chat session the test creates on the public site is cleared with /api/reset afterwards.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = "https://assistant.triseet.site"
UA = {"User-Agent": "team02-load-eval"}
RULE_MSG = "quiz tomorrow"  # handled by the rules, no AI call
AI_MSG = "tuần này mình hơi rối, sắp xếp giúp mình chuyện ôn môn hóa với"  # Vietnamese outside the rules -> AI


def call(url: str, body: dict | None) -> tuple[int, float, dict | None]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={**UA, "Content-Type": "application/json"} if data else UA)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    except Exception as e:  # noqa: BLE001 - connection refused, timeout, reset
        return -1, time.perf_counter() - t, {"error": type(e).__name__}
    ms = time.perf_counter() - t
    try:
        return code, ms, json.loads(raw)
    except ValueError:
        return code, ms, None


def burst(name: str, n: int, url: str, body: dict | None = None) -> list:
    out, gate = [None] * n, threading.Barrier(n)

    def worker(i: int) -> None:
        gate.wait()
        out[i] = call(url, body)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    codes = Counter(c for c, _, _ in out)
    lat = sorted(ms * 1000 for c, ms, _ in out if c == 200)
    pct = (lambda p: lat[min(len(lat) - 1, int(p * len(lat)))]) if lat else (lambda p: float("nan"))
    print(f"\n## {name}: {n} at once, wall {wall:.1f} s")
    print("status:", dict(sorted(codes.items())))
    if lat:
        print(f"200 latency ms: min {lat[0]:.0f}  p50 {statistics.median(lat):.0f}  p90 {pct(.9):.0f}  p99 {pct(.99):.0f}  max {lat[-1]:.0f}")
    errs = Counter(d.get("error") for c, _, d in out if c == -1 and d)
    if errs:
        print("client errors:", dict(errs))
    return out


def reset(base: str, results: list) -> None:
    ids = {d["session_id"] for _, _, d in results if isinstance(d, dict) and d.get("session_id")}
    for sid in ids:
        call(base + "/api/reset", {"session_id": sid})
        time.sleep(0.05)
    print(f"cleared {len(ids)} test sessions")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "local"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    if mode == "local":
        port = 8765
        db = Path(tempfile.mkdtemp()) / "load.db"
        env = {**os.environ, "ASSISTANT_LLM": "none", "ASSISTANT_DB": str(db), "PYTHONPATH": str(ROOT / "src")}
        srv = subprocess.Popen([sys.executable, "-m", "assistant", "serve", "--port", str(port)], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(50):
                if call(base + "/api/health", None)[0] == 200:
                    break
                time.sleep(0.2)
            burst("local chat (rules)", n, base + "/api/chat", {"message": RULE_MSG})
            burst("local chat (rules), second wave", n, base + "/api/chat", {"message": RULE_MSG})
            burst("local page", n, base + "/")
        finally:
            srv.terminate()
        return
    burst("public page /", n, PUBLIC + "/")
    burst("public /api/health", n, PUBLIC + "/api/health")
    chat = burst("public /api/chat (rules message)", n, PUBLIC + "/api/chat", {"message": RULE_MSG})
    time.sleep(15)  # let the Cloudflare block expire
    reset(PUBLIC, chat)
    time.sleep(12)
    ai = burst("public /api/chat (AI message), 8 at once = rate-limit ceiling", 8, PUBLIC + "/api/chat", {"message": AI_MSG})
    for c, ms, d in sorted(ai, key=lambda r: r[1]):
        print(f"  {c} {ms:5.1f} s  intent={d.get('intent') if isinstance(d, dict) else None}")
    time.sleep(12)
    reset(PUBLIC, ai)


if __name__ == "__main__":
    main()
