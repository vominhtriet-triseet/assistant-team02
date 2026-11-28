"""Step-by-step profiling from user input to output, with a right/wrong check at every step.

Each test case goes through the same six steps as the HTTP handler. For every step the
script logs the time in seconds and whether that step's result was correct:

  S1 Validate request   JSON body decoded, message accepted or rejected as expected
  S2 Load session       SQLite returns the state saved by the previous turn
  S3 Understand message language, intent and extracted tasks match the expected result
  S4 Plan schedule      schedule obeys every hard constraint (or a warning names the task)
  S5 Save session       the stored record equals the reply
  S6 Build reply        JSON reply has every documented field and round-trips

40 test cases: the 33 Feature 1 scenarios plus 7 for notes, quizzes, offices and invalid input.

    python eval/trace_eval.py      -> eval/results/trace-<commit>.{md,json,log}
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval"))
import assistant.service as service  # noqa: E402
from assistant import storage  # noqa: E402
from assistant.service import Session, process_request  # noqa: E402
from feature1_eval import SCENARIOS, TODAY, find, oracle  # noqa: E402

FIELDS = ("intent", "lang", "message", "tasks", "priorities", "schedule", "warnings", "assumptions", "facts",
          "highlights", "suggestions", "notes", "citations", "study")
STEPS = ["S1 Validate request", "S2 Load session", "S3 Understand message", "S4 Plan schedule", "S5 Save session", "S6 Build reply"]

EXTRA = [
    {"id": "K01", "category": "knowledge", "turns": ["save note: Derivatives - the derivative of x^2 is 2x #calculus"],
     "intent": "knowledge", "message_contains": "Saved note #1"},
    {"id": "K02", "category": "knowledge", "turns": ["lưu ghi chú: Giải tích - đạo hàm và tích phân", "tìm ghi chú về giai tich"],
     "intent": "knowledge", "lang": "vi", "message_contains": "Giải tích"},
    {"id": "Q01", "category": "study", "turns": ["save note: Photosynthesis - Photosynthesis turns light energy into chemical energy in chloroplasts.",
                                                  "quiz me on photosynthesis"], "intent": "study", "message_contains": "Question 1/1"},
    {"id": "Q02", "category": "study", "turns": ["save note: Photosynthesis - Photosynthesis turns light energy into chemical energy in chloroplasts.",
                                                  "quiz me on photosynthesis", "chloroplasts"], "intent": "study", "message_contains": "Correct!"},
    {"id": "O01", "category": "office", "turns": ["Where is the library?"], "intent": "office", "message_contains": "B.201"},
    {"id": "O02", "category": "office", "turns": ["Thư viện ở đâu?"], "intent": "office", "lang": "vi", "message_contains": "phòng B.201"},
    {"id": "V01", "category": "invalid input", "turns": ["   "], "reject": True},
]


def check_understanding(sc: dict, response: dict) -> tuple[bool, list[str], int, int]:
    """Intent, language and every expected task field. Returns (ok, problems, correct fields, checked fields)."""
    problems, correct, checked = [], 0, 0
    tasks = response["tasks"]
    wanted_intent = sc.get("intent") or ("clarification" if sc.get("feasible") is None and "cap" in sc else None)
    if wanted_intent is None and sc.get("feasible") is not None:
        wanted_intent = "planning"
    for label, want, got in (("intent", wanted_intent, response["intent"]), ("lang", sc.get("lang", "en" if "cap" in sc else None), response["lang"]),
                             ("task count", sc.get("tasks"), len(tasks))):
        if want is None:
            continue
        checked += 1
        if want == got:
            correct += 1
        else:
            problems.append(f"{label}: expected {want}, got {got}")
    for key, field in (("deadlines", "deadline"), ("times", "deadline_time"), ("hours", "hours"), ("priority", "priority"), ("status", "status")):
        for fragment, want in sc.get(key, {}).items():
            checked += 1
            match = find(tasks, fragment)
            if match and match[0][field] == want:
                correct += 1
            else:
                problems.append(f"{fragment} {field}: expected {want}, got {match[0][field] if match else 'no task'}")
    if "message_contains" in sc:
        checked += 1
        if sc["message_contains"].lower() in response["message"].lower():
            correct += 1
        else:
            problems.append(f"message should mention {sc['message_contains']!r}")
    if "min_tasks" in sc:
        checked += 1
        if len(tasks) >= sc["min_tasks"]:
            correct += 1
        else:
            problems.append(f"expected at least {sc['min_tasks']} tasks from the goal, got {len(tasks)}")
    return not problems, problems, correct, checked


def run_case(sc: dict, db: str) -> dict:
    sid = sc["id"].lower()
    timings = {s: 0.0 for s in STEPS}
    ok = {s: True for s in STEPS}
    notes: list[str] = []
    schedule_time = [0.0]
    real_build = service.build_schedule

    def timed_build(*args, **kwargs):
        start = time.perf_counter()
        result = real_build(*args, **kwargs)
        schedule_time[0] += time.perf_counter() - start
        return result

    service.build_schedule = timed_build
    previous_tasks = None
    response = None
    try:
        for message in sc["turns"]:
            body = json.dumps({"message": message, "session_id": sid}).encode()
            schedule_time[0] = 0.0
            # S1 validate
            t0 = time.perf_counter()
            data = json.loads(body.decode("utf-8"))
            valid = isinstance(data.get("message"), str) and bool(data["message"].strip())
            t1 = time.perf_counter()
            timings[STEPS[0]] += t1 - t0
            if sc.get("reject"):
                if valid:
                    ok[STEPS[0]] = False
                    notes.append("blank message was accepted")
                try:  # the service must refuse it too
                    process_request(message, Session(), today=TODAY)
                    ok[STEPS[0]] = False
                    notes.append("service accepted a blank message")
                except ValueError:
                    pass
                return {"id": sc["id"], "category": sc["category"], "turns": len(sc["turns"]), "timings": timings,
                        "ok": ok, "pass": all(ok.values()), "notes": notes or ["rejected as expected"], "fields": (0, 0)}
            # S2 load
            t1 = time.perf_counter()
            with closing(storage.connect(db)) as conn:
                session = storage.load(conn, sid) or Session()
            t2 = time.perf_counter()
            timings[STEPS[1]] += t2 - t1
            loaded = [t.to_dict() for t in session.tasks]
            if previous_tasks is not None and loaded != previous_tasks:
                ok[STEPS[1]] = False
                notes.append("loaded session differs from the previous reply")
            # S3 + S4 understand and plan (S4 measured inside, S3 is the rest)
            t2 = time.perf_counter()
            response = process_request(message, session, today=TODAY)
            t3 = time.perf_counter()
            timings[STEPS[3]] += schedule_time[0]
            timings[STEPS[2]] += (t3 - t2) - schedule_time[0]
            # S5 save
            t3 = time.perf_counter()
            with closing(storage.connect(db)) as conn:
                storage.save(conn, sid, session)
                stored = storage.load(conn, sid)
            t4 = time.perf_counter()
            timings[STEPS[4]] += t4 - t3
            if [t.to_dict() for t in stored.tasks] != response["tasks"]:
                ok[STEPS[4]] = False
                notes.append("stored tasks differ from the reply")
            # S6 reply
            t4 = time.perf_counter()
            raw = json.dumps({"session_id": sid, **response}, ensure_ascii=False).encode("utf-8")
            back = json.loads(raw)
            t5 = time.perf_counter()
            timings[STEPS[5]] += t5 - t4
            missing = [f for f in FIELDS if f not in back]
            if missing:
                ok[STEPS[5]] = False
                notes.append(f"reply missing {missing}")
            previous_tasks = response["tasks"]
    finally:
        service.build_schedule = real_build

    understood, problems, correct, checked = check_understanding(sc, response)
    if not understood:
        ok[STEPS[2]] = False
        notes += problems
    if "cap" in sc and sc.get("cap") is not None:
        violations = oracle(response["schedule"] or [], response["tasks"], response["warnings"], sc["cap"],
                            session.dependencies, TODAY)
        expected_warning = sc.get("feasible") is False
        if violations or (expected_warning and not response["warnings"]) or (sc.get("feasible") and response["warnings"]):
            ok[STEPS[3]] = False
            notes += violations or [f"warnings {response['warnings']} vs feasible={sc.get('feasible')}"]
    elif sc.get("feasible") is None and "cap" in sc and response["schedule"]:
        ok[STEPS[3]] = False
        notes.append("schedule shown although information is missing")
    return {"id": sc["id"], "category": sc["category"], "turns": len(sc["turns"]), "timings": timings, "ok": ok,
            "pass": all(ok.values()), "notes": notes, "fields": (correct, checked), "intent": response["intent"]}


def pctl(values, p):
    s = sorted(values)
    return s[max(0, -(-p * len(s) // 100) - 1)]


def main() -> int:
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    cases = [dict(sc) for sc in SCENARIOS["scenarios"]] + EXTRA
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "trace.db")
        storage.connect(db).close()
        for sc in cases[:5]:  # warm up imports and caches so the first case is not penalised
            run_case(sc, str(Path(tmp) / "warm.db"))
        results = [run_case(sc, db) for sc in cases]

    log = []
    for r in results:
        total = sum(r["timings"].values())
        log.append(f"[{r['id']}] {r['category']} turns={r['turns']} total={total:.6f}s {'PASS' if r['pass'] else 'FAIL'}")
        for step in STEPS:
            log.append(f"    {step:<22} {r['timings'][step]:.6f}s  {'OK' if r['ok'][step] else 'WRONG'}")
        for note in r["notes"]:
            log.append(f"    note: {note}")

    passed = sum(r["pass"] for r in results)
    correct = sum(r["fields"][0] for r in results)
    checked = sum(r["fields"][1] for r in results)
    totals = [sum(r["timings"].values()) for r in results if r["turns"]]
    md = [f"# Step-by-step profiling — version `{commit}`", "",
          f"{len(results)} test cases, from input to output, run on {date.today()} (scenario dates resolved against {TODAY}). "
          "Times are seconds summed over all turns of a case; every step is checked right/wrong.", "",
          "## Summary per step", "", "| Step | Mean s | P95 s | Max s | Share of time | Correct |", "|---|---|---|---|---|---|"]
    grand = sum(totals)
    for step in STEPS:
        vals = [r["timings"][step] for r in results]
        md.append(f"| {step} | {sum(vals) / len(vals):.5f} | {pctl(vals, 95):.5f} | {max(vals):.5f} | "
                  f"{100 * sum(vals) / grand:.1f}% | {sum(r['ok'][step] for r in results)}/{len(results)} |")
    md += ["", f"End to end: mean {sum(totals) / len(totals):.5f} s, P95 {pctl(totals, 95):.5f} s, max {max(totals):.5f} s. "
           f"Cases passing every step: {passed}/{len(results)}. Field-level accuracy of step S3: {correct}/{checked} = {100 * correct / checked:.1f}%.", "",
           "## Every test case", "", "| ID | Category | Turns | " + " | ".join(s.split(' ', 1)[0] for s in STEPS) + " | Total s | Result | Note |",
           "|---|---|---|" + "---|" * len(STEPS) + "---|---|---|"]
    for r in results:
        cells = [f"{r['timings'][s]:.4f} {'✓' if r['ok'][s] else '✗'}" for s in STEPS]
        md.append(f"| {r['id']} | {r['category']} | {r['turns']} | " + " | ".join(cells) +
                  f" | {sum(r['timings'].values()):.4f} | {'Pass' if r['pass'] else 'Fail'} | {'; '.join(r['notes'])[:140] or '-'} |")
    out = ROOT / "eval" / "results" / f"trace-{commit}"
    out.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    out.with_suffix(".log").write_text("\n".join(log) + "\n", encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps({"version": commit, "cases": results, "accuracy": [correct, checked]},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(md[:16]))
    print(f"\nFailed: {[r['id'] for r in results if not r['pass']]}\nResults: {out.with_suffix('.md').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
