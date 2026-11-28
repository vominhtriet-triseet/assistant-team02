"""Extra simulations: a 25-user peak on the live site, and two incidents on a local server.

    python eval/sim_extra_eval.py peak        # assistant.triseet.site, 25 users, 60 s, paced under the 8-per-10-s rate limit
    python eval/sim_extra_eval.py incidents   # local: (a) model dies mid-run, (b) server killed and restarted
    python eval/sim_extra_eval.py all

Peak: 25 virtual students start together and chat for 60 s. Each picks a conversation at random from the 100
first-time-user conversations (eval/stability_eval.py), so about 8% of messages need the AI model. One shared pacer
keeps the whole run at 7 requests per 10.5 s (one IP), so the timer starts only when a request is actually sent.
The path of every message (rules or AI) is known in advance by replaying it locally with a stand-in model.
After each planning conversation, "show my plan" reads the stored plan back and it is compared with the last reply.

Incidents run on this machine with a temporary database. (a) uses a stand-in model process that answers like Ollama;
it is killed while a request is waiting for it. (b) kills the server process while requests are in flight, restarts it
on the same database and times how long until it answers again.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from contextlib import closing
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval"))
from assistant import llm, storage  # noqa: E402
from assistant.service import Session, process_request  # noqa: E402
from quality_eval import LLM_MESSAGE, PUBLIC, SCENARIOS, free_port, latency, post, version  # noqa: E402
import stability_eval as se  # noqa: E402


# ---------------------------------------------------------------- path of each message

class Spy:
    name = "spy"

    def __init__(self):
        self.calls = 0

    def complete_json(self, system, user, timeout=0):
        self.calls += 1
        raise llm.LLMError("spy")


def paths_of(turns: list[str]) -> list[str]:
    session, out = Session(), []
    for message in turns:
        spy = Spy()
        try:
            process_request(message, session, today=date.today(), provider=spy)
        except Exception:  # noqa: BLE001
            pass
        out.append("ai" if spy.calls else "rules")
    return out


# ---------------------------------------------------------------- peak: 25 users on the live site

class Pacer:
    """At most `limit` requests in any `window` seconds, shared by every user thread."""

    def __init__(self, limit: int = 7, window: float = 10.5):
        self.limit, self.window, self.sent, self.lock = limit, window, deque(), threading.Lock()

    def wait(self):
        while True:
            with self.lock:
                now = time.time()
                while self.sent and now - self.sent[0] >= self.window:
                    self.sent.popleft()
                if len(self.sent) < self.limit:
                    self.sent.append(now)
                    return
            time.sleep(0.05)


def plan_key(tasks: list[dict]) -> list:
    return sorted((t.get("title"), t.get("deadline"), t.get("status")) for t in tasks)


def peak(users: int = 25, seconds: int = 60) -> dict:
    convs = [(cid, turns, paths_of(turns)) for cid, _cat, turns, _spec in se.CASES]
    pacer, lock = Pacer(), threading.Lock()
    out = {"requests": [], "checks": [], "conversations": 0, "pacer_wait": []}
    barrier = threading.Barrier(users)
    stop_at = [0.0]

    def user(uid: int):
        rng = random.Random(1000 + uid)
        barrier.wait()
        while time.time() < stop_at[0]:
            cid, turns, paths = rng.choice(convs)
            sid, body = None, {}
            for message, path in zip(turns, paths):
                if time.time() >= stop_at[0]:
                    break
                t0 = time.time()
                pacer.wait()
                waited = time.time() - t0
                status, body, secs = post(PUBLIC, {"message": message, "session_id": sid}, timeout=120)
                with lock:
                    out["requests"].append({"user": uid, "conv": cid, "path": path, "status": status, "seconds": secs})
                    out["pacer_wait"].append(waited)
                if status != 200:
                    break
                sid = body.get("session_id")
                time.sleep(rng.uniform(0.3, 1.5))
            else:
                with lock:
                    out["conversations"] += 1
                if body.get("intent") == "planning" and body.get("tasks"):
                    pacer.wait()
                    status, shown, secs = post(PUBLIC, {"message": "show my plan", "session_id": sid}, timeout=120)
                    with lock:
                        out["checks"].append({"conv": cid, "status": status,
                                              "match": status == 200 and plan_key(shown.get("tasks", [])) == plan_key(body["tasks"])})
            if sid:
                post(PUBLIC, {"session_id": sid}, path="/api/reset", timeout=30)

    threads = [threading.Thread(target=user, args=(u,)) for u in range(users)]
    start = time.time()
    stop_at[0] = start + seconds + 1.0  # threads start after the barrier, within the first second
    [t.start() for t in threads]
    [t.join() for t in threads]
    out["wall"] = time.time() - start
    return out


def peak_summary(out: dict) -> dict:
    req = out["requests"]
    res = {"requests": len(req), "conversations": out["conversations"], "wall_s": round(out["wall"], 1),
           "errors": sum(r["status"] != 200 for r in req), "rate_limited": sum(r["status"] == 429 for r in req),
           "checks": len(out["checks"]), "stored_ne_reply": sum(not c["match"] for c in out["checks"]),
           "offered_rps": round(len(req) / out["wall"], 2)}
    for name, rows in (("all", req), ("rules", [r for r in req if r["path"] == "rules"]), ("ai", [r for r in req if r["path"] == "ai"])):
        ok = [r["seconds"] for r in rows if r["status"] == 200]
        res[name] = {"n": len(rows), "ok": len(ok), **({k: round(v, 1) for k, v in latency(ok).items() if k != "n"} if ok else {})}
        if ok:
            res[name]["within_1s"] = sum(s <= 1 for s in ok)
            res[name]["within_5s"] = sum(s <= 5 for s in ok)
            res[name]["within_10s"] = sum(s <= 10 for s in ok)
    return res


# ---------------------------------------------------------------- incidents (local)

STUB = r'''
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        time.sleep(1.0)
        content = json.dumps({"tasks": [{"title": "Bài tập đồ thị và cây nhị phân", "kind": "assignment",
                                          "deadline": None, "hours": 3}], "hours_per_day": None})
        body = json.dumps({"message": {"content": content}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def wait_port(port: int, timeout: float = 15) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.02)
    return False


def start_app(db: str, port: int, env_extra: dict) -> subprocess.Popen:
    code = f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r}); from assistant.server import main; main(['--port', '{port}'])"
    env = {**os.environ, "ASSISTANT_DB": db, "PYTHONIOENCODING": "utf-8", **env_extra}
    return subprocess.Popen([sys.executable, "-c", code], env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stored(db: str, sid: str) -> list:
    with closing(storage.connect(db)) as conn:
        s = storage.load(conn, sid)
    return plan_key([t.to_dict() for t in s.tasks]) if s else []


def incident_model(n: int = 12, kill_at: int = 6) -> dict:
    """(a) The model process dies while request `kill_at` is waiting for it."""
    tmp = tempfile.TemporaryDirectory()
    db, port, mport = str(Path(tmp.name) / "a.db"), free_port(), free_port()
    model = subprocess.Popen([sys.executable, "-c", STUB, str(mport)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_port(mport)
    app = start_app(db, port, {"ASSISTANT_LLM": "ollama", "OLLAMA_HOST": f"http://127.0.0.1:{mport}"})
    wait_port(port)
    base, rows, sessions = f"http://127.0.0.1:{port}", [], {}
    try:
        for i in range(1, n + 1):
            killer = None
            if i == kill_at:  # kill the model 0.4 s into this request, while the app waits for its 1 s answer
                killer = threading.Timer(0.4, model.kill)
                killer.start()
            status, body, secs = post(base, {"message": LLM_MESSAGE}, timeout=130)
            if killer:
                killer.join()
            sid = body.get("session_id")
            src = sorted({t.get("source") for t in body.get("tasks", [])})
            sessions[sid] = plan_key(body.get("tasks", []))
            rows.append({"i": i, "status": status, "seconds": round(secs, 2), "intent": body.get("intent"), "sources": src,
                         "model_alive": model.poll() is None, "stored_eq_reply": stored(db, sid) == sessions[sid] if sid else None})
        intact = sum(stored(db, sid) == key for sid, key in sessions.items())
    finally:
        model.kill()
        app.terminate()
        app.wait(10)
        tmp.cleanup()
    return {"rows": rows, "sessions": len(sessions), "intact_after": intact}


def incident_restart(convs: int = 20, inflight: int = 5) -> dict:
    """(b) Kill the server while `inflight` requests are running, restart it on the same database."""
    tmp = tempfile.TemporaryDirectory()
    db, port = str(Path(tmp.name) / "b.db"), free_port()
    base = f"http://127.0.0.1:{port}"
    app = start_app(db, port, {"ASSISTANT_LLM": "none"})
    wait_port(port)
    rng, done = random.Random(7), {}
    for sc in rng.sample(SCENARIOS, convs):
        sid, body = None, {}
        for m in sc["turns"]:
            status, body, _ = post(base, {"message": m, "session_id": sid})
            sid = body.get("session_id")
        done[sid] = plan_key(body.get("tasks", []))
    # requests in flight when the process dies
    flying, results = [rng.choice(SCENARIOS)["turns"][0] for _ in range(inflight)], [None] * inflight
    sids = list(done)[:inflight]

    def fly(k):
        results[k] = post(base, {"message": flying[k], "session_id": sids[k]}, timeout=10)

    threads = [threading.Thread(target=fly, args=(k,)) for k in range(inflight)]
    [t.start() for t in threads]
    time.sleep(0.01)
    killed_at = time.perf_counter()
    app.kill()
    app.wait(10)
    [t.join() for t in threads]
    restart_at = time.perf_counter()
    app = start_app(db, port, {"ASSISTANT_LLM": "none"})
    first_ok = None
    try:
        while time.perf_counter() - restart_at < 30:
            status, _, _ = post(base, {"message": "show my plan", "session_id": list(done)[-1]}, timeout=2)
            if status == 200:
                first_ok = time.perf_counter()
                break
            time.sleep(0.02)
        failed = sum(1 for r in results if r[0] != 200)
        # every session must hold either its state before the in-flight request or the in-flight reply (no half writes)
        consistent = 0
        for k, sid in enumerate(sids):
            now = stored(db, sid)
            after = plan_key(results[k][1].get("tasks", [])) if results[k][0] == 200 else None
            consistent += now in (done[sid], after)
        untouched = [sid for sid in done if sid not in sids]
        intact = sum(stored(db, sid) == done[sid] for sid in untouched)
    finally:
        app.terminate()
        app.wait(10)
        tmp.cleanup()
    return {"sessions": convs, "inflight": inflight, "inflight_failed": failed, "inflight_consistent": consistent,
            "untouched": len(untouched), "untouched_intact": intact,
            "restart_to_answer_s": round(first_ok - restart_at, 2) if first_ok else None,
            "kill_to_answer_s": round(first_ok - killed_at, 2) if first_ok else None}


def ollama_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=0.5):
            return True
    except OSError:
        return False


def incident_live(base: str, n: int = 12, kill_at: int = 6, delay: float = 1.0) -> dict:
    """(a) on the real machine: the real Ollama is killed while request `kill_at` is waiting for it.

    Run on the PC that hosts both the app and Ollama. Stored data is checked through the API ("show my plan")."""
    if not ollama_up():
        raise SystemExit("Ollama is not running on 127.0.0.1:11434; start it first.")
    kill = ["taskkill", "/F", "/T", "/IM", "ollama.exe"]
    rows, sessions = [], {}
    for i in range(1, n + 1):
        killer = None
        if i == kill_at:
            killer = threading.Timer(delay, lambda: subprocess.run(kill, capture_output=True))
            killer.start()
        status, body, secs = post(base, {"message": LLM_MESSAGE}, timeout=180)
        if killer:
            killer.join()
        sid = body.get("session_id")
        tasks = body.get("tasks", [])
        row = {"i": i, "status": status, "seconds": round(secs, 2), "intent": body.get("intent"),
               "sources": sorted({t.get("source") for t in tasks}), "ollama_up": ollama_up()}
        if sid:
            sessions[sid] = plan_key(tasks)
            st, shown, _ = post(base, {"message": "show my plan", "session_id": sid})
            row["stored_eq_reply"] = st == 200 and (not tasks or plan_key(shown.get("tasks", [])) == sessions[sid])
        rows.append(row)
        print(row, flush=True)
    intact = 0
    for sid, key in sessions.items():
        st, shown, _ = post(base, {"message": "show my plan", "session_id": sid})
        intact += st == 200 and (not key or plan_key(shown.get("tasks", [])) == key)
        post(base, {"session_id": sid}, path="/api/reset")
    return {"base": base, "kill_at": kill_at, "kill_delay_s": delay, "rows": rows, "sessions": len(sessions), "intact_after": intact,
            "note": "Restart Ollama after this run."}


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("section", choices=["peak", "incidents", "incident-live", "all"])
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="app URL for incident-live (run on the PC that hosts Ollama)")
    args = ap.parse_args()
    ver, res = version(), {}
    if args.section == "incident-live":
        res["incident_live"] = incident_live(args.base)
    if args.section in ("incidents", "all"):
        res["incident_model"] = incident_model()
        res["incident_restart"] = incident_restart()
    if args.section in ("peak", "all"):
        raw = peak()
        res["peak"] = peak_summary(raw)
        res["peak_raw"] = raw
    out = ROOT / "eval" / "results" / f"simextra-{ver}-{args.section}.json"
    out.write_text(json.dumps({"version": ver, "run": time.strftime("%Y-%m-%dT%H:%M:%S"), **res}, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "peak_raw"}, ensure_ascii=False, indent=1))
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
