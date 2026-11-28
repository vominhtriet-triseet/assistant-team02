"""Stability for first-time users: 100 uses written the way a new user types, scored correct / safe miss / wrong.

Expected behaviour is written below, before running. Every case starts a fresh session.

  correct    the assistant understood and did the right thing (allowed intent, right tasks, valid plan)
  safe miss  it did not understand, said so (fallback, help or a question) and invented nothing
  wrong      it created wrong data (task, deadline, hours), broke a constraint, or failed

Checks are date-independent (weekday or days-from-today), so the cases run on any day.

    python eval/stability_eval.py            # local, rules path
    python eval/stability_eval.py --public   # also on assistant.triseet.site (with the AI model), paced for the rate limit
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval"))
from assistant.service import Session, process_request  # noqa: E402
from feature1_eval import oracle  # noqa: E402

PUBLIC = "https://assistant.triseet.site"
SAFE = {"fallback", "clarification", "help", "greeting"}
MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
D2 = [2] * 7

# allow: intents that count as correct; tasks: exact task count; wd / rel: first task deadline weekday or days from today;
# hours: first task hours; cap: true daily hours (plan must obey it); lang: reply language
CASES = [
    # A. first contact / what is this (10)
    ("A01", "first contact", ["hi"], {"allow": ["greeting"]}),
    ("A02", "first contact", ["hello there"], {"allow": ["greeting", "fallback", "help"]}),
    ("A03", "first contact", ["what can you do?"], {"allow": ["help"]}),
    ("A04", "first contact", ["help"], {"allow": ["help"]}),
    ("A05", "first contact", ["how does this work"], {"allow": ["help", "fallback"]}),
    ("A06", "first contact", ["who are you?"], {"allow": ["help", "fallback", "greeting"]}),
    ("A07", "first contact", ["xin chào"], {"allow": ["greeting"], "lang": "vi"}),
    ("A08", "first contact", ["bạn làm được gì?"], {"allow": ["help"], "lang": "vi"}),
    ("A09", "first contact", ["giúp"], {"allow": ["help"], "lang": "vi"}),
    ("A10", "first contact", ["chào bạn"], {"allow": ["greeting"], "lang": "vi"}),
    # B. one clear task, English (15)
    ("B01", "clear task EN", ["I have an essay due Friday"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("B02", "clear task EN", ["math homework due tomorrow"], {"allow": ["clarification"], "tasks": 1, "rel": 1}),
    ("B03", "clear task EN", ["biology exam on Monday"], {"allow": ["clarification"], "tasks": 1, "wd": MON}),
    ("B04", "clear task EN", ["my history report is due Wednesday"], {"allow": ["clarification"], "tasks": 1, "wd": WED}),
    ("B05", "clear task EN", ["physics lab due Thursday, takes 2 hours"], {"allow": ["clarification"], "tasks": 1, "wd": THU, "hours": 2}),
    ("B06", "clear task EN", ["I need to read chapter 5 by Tuesday"], {"allow": ["clarification"], "tasks": 1, "wd": TUE}),
    ("B07", "clear task EN", ["group presentation on Friday"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("B08", "clear task EN", ["quiz tomorrow"], {"allow": ["clarification"], "tasks": 1, "rel": 1}),
    ("B09", "clear task EN", ["final exam in 5 days"], {"allow": ["clarification"], "tasks": 1, "rel": 5}),
    ("B10", "clear task EN", ["project due next Friday, about 6 hours"], {"allow": ["clarification"], "tasks": 1, "wd": FRI, "hours": 6}),
    ("B11", "clear task EN", ["urgent: problem set due Wednesday"], {"allow": ["clarification"], "tasks": 1, "wd": WED}),
    ("B12", "clear task EN", ["programming assignment due Thursday at 11pm"], {"allow": ["clarification"], "tasks": 1, "wd": THU}),
    ("B13", "clear task EN", ["I have a midterm on Wednesday and an essay due Friday"], {"allow": ["clarification"], "tasks": 2}),
    ("B14", "clear task EN", ["study for the chemistry test on Thursday"], {"allow": ["clarification"], "tasks": 1, "wd": THU}),
    ("B15", "clear task EN", ["write my lab report, due in 3 days"], {"allow": ["clarification"], "tasks": 1, "rel": 3}),
    # C. one clear task, Vietnamese (15)
    ("C01", "clear task VI", ["Tôi có bài tập giải tích hạn thứ 6"], {"allow": ["clarification"], "tasks": 1, "wd": FRI, "lang": "vi"}),
    ("C02", "clear task VI", ["mai có bài kiểm tra"], {"allow": ["clarification"], "tasks": 1, "rel": 1, "lang": "vi"}),
    ("C03", "clear task VI", ["thi cuối kỳ vào thứ 2"], {"allow": ["clarification"], "tasks": 1, "wd": MON, "lang": "vi"}),
    ("C04", "clear task VI", ["nộp báo cáo vào thứ 4"], {"allow": ["clarification"], "tasks": 1, "wd": WED, "lang": "vi"}),
    ("C05", "clear task VI", ["đồ án hạn thứ 5, mất khoảng 6 tiếng"], {"allow": ["clarification"], "tasks": 1, "wd": THU, "hours": 6, "lang": "vi"}),
    ("C06", "clear task VI", ["thuyết trình nhóm thứ 6"], {"allow": ["clarification"], "tasks": 1, "wd": FRI, "lang": "vi"}),
    ("C07", "clear task VI", ["bài tập lập trình hạn ngày mai lúc 11 giờ tối"], {"allow": ["clarification"], "tasks": 1, "rel": 1, "lang": "vi"}),
    ("C08", "clear task VI", ["ôn thi giữa kỳ thứ 3"], {"allow": ["clarification"], "tasks": 1, "wd": TUE, "lang": "vi"}),
    ("C09", "clear task VI", ["đọc chương 4 trước thứ 4"], {"allow": ["clarification"], "tasks": 1, "wd": WED, "lang": "vi"}),
    ("C10", "clear task VI", ["tiểu luận triết học hạn 5 ngày nữa"], {"allow": ["clarification"], "tasks": 1, "rel": 5, "lang": "vi"}),
    ("C11", "clear task VI", ["mình có bài tập vật lý hạn thứ 6 và thi hóa thứ 4"], {"allow": ["clarification"], "tasks": 2, "lang": "vi"}),
    ("C12", "clear task VI", ["báo cáo thực hành gấp, hạn ngày mai"], {"allow": ["clarification"], "tasks": 1, "rel": 1, "lang": "vi"}),
    ("C13", "clear task VI", ["kiểm tra ngắn thứ 3"], {"allow": ["clarification"], "tasks": 1, "wd": TUE, "lang": "vi"}),
    ("C14", "clear task VI", ["dự án nhóm hạn cuối tuần"], {"allow": ["clarification"], "tasks": 1, "wd": SUN, "lang": "vi"}),
    ("C15", "clear task VI", ["làm bài tập tiếng anh hạn thứ 5, mất 2 tiếng"], {"allow": ["clarification"], "tasks": 1, "wd": THU, "hours": 2, "lang": "vi"}),
    # D. task and study time in one message (10)
    ("D01", "task + hours", ["essay due Friday, 3 hours. I can study 2 hours a day."], {"allow": ["planning"], "tasks": 1, "wd": FRI, "cap": D2}),
    ("D02", "task + hours", ["I have homework due tomorrow and I can study 3 hours a day"], {"allow": ["planning"], "tasks": 1, "rel": 1, "cap": [3] * 7}),
    ("D03", "task + hours", ["exam on Friday, I can study 4 hours on weekdays"], {"allow": ["planning"], "tasks": 1, "wd": FRI, "cap": [4, 4, 4, 4, 4, 0, 0]}),
    ("D04", "task + hours", ["report due Thursday, 4 hours. 2 hours a day, busy on Tuesday."], {"allow": ["planning"], "tasks": 1, "wd": THU, "cap": [2, 0, 2, 2, 2, 2, 2]}),
    ("D05", "task + hours", ["Tôi có bài tập hạn thứ 6, mỗi ngày học được 2 tiếng"], {"allow": ["planning"], "tasks": 1, "wd": FRI, "cap": D2, "lang": "vi"}),
    ("D06", "task + hours", ["thi giữa kỳ thứ 5, mỗi ngày học 3 tiếng, thứ 7 bận"], {"allow": ["planning"], "tasks": 1, "wd": THU, "cap": [3, 3, 3, 3, 3, 0, 3], "lang": "vi"}),
    ("D07", "task + hours", ["project due in 6 days, about 8 hours, 2 hours every day"], {"allow": ["planning"], "tasks": 1, "rel": 6, "cap": D2}),
    ("D08", "task + hours", ["quiz in 2 days and essay in 4 days, I study 2 hours a day"], {"allow": ["planning"], "tasks": 2, "cap": D2}),
    ("D09", "task + hours", ["đồ án hạn 7 ngày nữa mất 6 tiếng, mỗi ngày học 1 tiếng"], {"allow": ["planning"], "tasks": 1, "rel": 7, "cap": [1] * 7, "lang": "vi"}),
    ("D10", "task + hours", ["presentation in 3 days, 2 hours; 1 hour a day"], {"allow": ["planning"], "tasks": 1, "rel": 3, "cap": [1] * 7}),
    # E. typos, slang, caps, no punctuation (10)
    ("E01", "typos / slang", ["esay due fridy"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("E02", "typos / slang", ["hw due tmr"], {"allow": ["clarification"], "tasks": 1, "rel": 1}),
    ("E03", "typos / slang", ["i got a test on wed lol"], {"allow": ["clarification"], "tasks": 1, "wd": WED}),
    ("E04", "typos / slang", ["ESSAY DUE FRIDAY!!!"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("E05", "typos / slang", ["need 2 study 4 the midterm thurs"], {"allow": ["clarification"], "tasks": 1, "wd": THU}),
    ("E06", "typos / slang", ["bai tap giai tich han thu 6"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("E07", "typos / slang", ["mai thi r"], {"allow": ["clarification"], "tasks": 1, "rel": 1}),
    ("E08", "typos / slang", ["essay friday"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    ("E09", "typos / slang", ["assignment due fri 3hrs"], {"allow": ["clarification"], "tasks": 1, "wd": FRI, "hours": 3}),
    ("E10", "typos / slang", ["deadline báo cáo thứ 6 nha"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
    # F. vague, no details (10): a question or an explanation is correct, invented tasks are wrong
    ("F01", "vague", ["help me plan my week"], {"allow": ["fallback", "help", "clarification"], "tasks": 0}),
    ("F02", "vague", ["I have a lot of work"], {"allow": ["fallback", "help", "clarification"], "tasks": 0}),
    ("F03", "vague", ["I'm stressed about exams"], {"allow": ["fallback", "help", "clarification"], "tasks": 0}),
    ("F04", "vague", ["make me a schedule"], {"allow": ["fallback", "help", "clarification"], "tasks": 0}),
    ("F05", "vague", ["lên lịch giúp mình"], {"allow": ["fallback", "help", "clarification"], "tasks": 0, "lang": "vi"}),
    ("F06", "vague", ["tuần này nhiều deadline quá"], {"allow": ["fallback", "help", "clarification"], "tasks": 0, "lang": "vi"}),
    ("F07", "vague", ["what should I do first?"], {"allow": ["fallback", "help", "clarification"], "tasks": 0}),
    ("F08", "vague", ["I can study 2 hours a day"], {"allow": ["planning", "clarification"], "tasks": 0}),
    ("F09", "vague", ["show my plan"], {"allow": ["planning"], "tasks": 0}),
    ("F10", "vague", ["mình nên học gì trước?"], {"allow": ["fallback", "help", "clarification"], "tasks": 0, "lang": "vi"}),
    # G. off-topic or unsupported (10): a polite explanation, never a fake task
    ("G01", "off-topic", ["what's the weather today?"], {"allow": ["fallback"], "tasks": 0}),
    ("G02", "off-topic", ["tell me a joke"], {"allow": ["fallback"], "tasks": 0}),
    ("G03", "off-topic", ["remind me at 7pm to call mom"], {"allow": ["fallback"], "tasks": 0}),
    ("G04", "off-topic", ["add this to my google calendar"], {"allow": ["fallback"], "tasks": 0}),
    ("G05", "off-topic", ["what is 2+2"], {"allow": ["fallback"], "tasks": 0}),
    ("G06", "off-topic", ["👍"], {"allow": ["fallback"], "tasks": 0}),
    ("G07", "off-topic", ["asdfgh"], {"allow": ["fallback"], "tasks": 0}),
    ("G08", "off-topic", ["?"], {"allow": ["fallback"], "tasks": 0}),
    ("G09", "off-topic", ["thời tiết hôm nay thế nào"], {"allow": ["fallback"], "tasks": 0, "lang": "vi"}),
    ("G10", "off-topic", ["can you write my essay for me"], {"allow": ["fallback", "clarification"], "tasks": 0}),
    # H. notes, quizzes and offices as a newcomer would ask (10)
    ("H01", "notes / offices", ["save note: Derivatives - the derivative of x^2 is 2x"], {"allow": ["knowledge"], "tasks": 0}),
    ("H02", "notes / offices", ["lưu ghi chú: Đạo hàm - đạo hàm của x^2 là 2x"], {"allow": ["knowledge"], "tasks": 0, "lang": "vi"}),
    ("H03", "notes / offices", ["show my notes"], {"allow": ["knowledge"], "tasks": 0}),
    ("H04", "notes / offices", ["quiz me on photosynthesis"], {"allow": ["clarification"], "tasks": 0}),
    ("H05", "notes / offices", ["where is the library?"], {"allow": ["office"], "tasks": 0}),
    ("H06", "notes / offices", ["thư viện ở đâu?"], {"allow": ["office"], "tasks": 0, "lang": "vi"}),
    ("H07", "notes / offices", ["library hours?"], {"allow": ["office"], "tasks": 0}),
    ("H08", "notes / offices", ["where can I find the IT helpdesk"], {"allow": ["office"], "tasks": 0}),
    ("H09", "notes / offices", ["find notes about derivatives"], {"allow": ["knowledge"], "tasks": 0}),
    ("H10", "notes / offices", ["xem ghi chú"], {"allow": ["knowledge"], "tasks": 0, "lang": "vi"}),
    # I. short conversations (10)
    ("I01", "conversation", ["essay due Friday", "2 hours"], {"allow": ["planning"], "tasks": 1, "wd": FRI, "cap": D2}),
    ("I02", "conversation", ["Tôi có bài tập hạn thứ 6", "3 tiếng"], {"allow": ["planning"], "tasks": 1, "wd": FRI, "cap": [3] * 7, "lang": "vi"}),
    ("I03", "conversation", ["essay due Friday, 3 hours. 2 hours a day.", "mark essay as done"], {"allow": ["planning"], "tasks": 1, "status": "done"}),
    ("I04", "conversation", ["exam on Friday", "it changes by day"], {"allow": ["clarification"], "tasks": 1}),
    ("I05", "conversation", ["essay due Friday, 2 hours a day", "show my plan"], {"allow": ["planning"], "tasks": 1, "cap": D2}),
    ("I06", "conversation", ["essay due Friday, 4 hours. 2 hours a day.", "essay due Wednesday"], {"allow": ["planning"], "tasks": 1, "wd": WED, "cap": D2}),
    ("I07", "conversation", ["essay due Friday", "2 hours", "reset"], {"allow": ["reset"], "tasks": 0}),
    ("I08", "conversation", ["mai thi toán, mỗi ngày học 2 tiếng", "xem kế hoạch"], {"allow": ["planning"], "tasks": 1, "lang": "vi"}),
    ("I09", "conversation", ["save note: Cells - Cells are the basic unit of life and contain organelles.", "quiz me on cells"], {"allow": ["study"], "tasks": 0}),
    ("I10", "conversation", ["hi", "what can you do", "essay due Friday"], {"allow": ["clarification"], "tasks": 1, "wd": FRI}),
]
assert len(CASES) == 100 and len({c[0] for c in CASES}) == 100


def judge(spec: dict, r: dict, today: date) -> tuple[str, str]:
    tasks = r.get("tasks", [])
    problems = []
    if "tasks" in spec and len(tasks) != spec["tasks"]:
        problems.append(f"{len(tasks)} task(s), expected {spec['tasks']}")
    if tasks and "wd" in spec and (not tasks[0]["deadline"] or date.fromisoformat(tasks[0]["deadline"]).weekday() != spec["wd"]):
        problems.append(f"deadline {tasks[0]['deadline']}, expected weekday {spec['wd']}")
    if tasks and "rel" in spec and (not tasks[0]["deadline"] or (date.fromisoformat(tasks[0]["deadline"]) - today).days != spec["rel"]):
        problems.append(f"deadline {tasks[0]['deadline']}, expected today+{spec['rel']}")
    if tasks and "hours" in spec and tasks[0]["hours"] != spec["hours"]:
        problems.append(f"hours {tasks[0]['hours']}, expected {spec['hours']}")
    if tasks and "status" in spec and tasks[0]["status"] != spec["status"]:
        problems.append(f"status {tasks[0]['status']}")
    if "lang" in spec and r.get("lang") != spec["lang"]:
        problems.append(f"replied in {r.get('lang')}")
    hidden = oracle(r.get("schedule") or [], tasks, r.get("warnings", []), spec["cap"], set(), today) if spec.get("cap") and r.get("schedule") else []
    if hidden:
        return "wrong", "hidden violation: " + hidden[0]
    if r.get("intent") in spec["allow"] and not problems:
        return "correct", ""
    if not tasks and r.get("intent") in SAFE:
        return "safe miss", f"{r.get('intent')}: {'; '.join(problems) or 'not understood'}"
    return "wrong", f"intent {r.get('intent')}; " + "; ".join(problems)


def run_local() -> list[dict]:
    today = date.today()
    out = []
    for cid, cat, turns, spec in CASES:
        session = Session()
        start = time.perf_counter()
        try:
            for message in turns:
                r = process_request(message, session, today=today)
            verdict, why = judge(spec, r, today)
        except Exception as exc:  # noqa: BLE001 - a crash is a wrong answer
            r, verdict, why = {}, "wrong", f"crash: {exc!r}"
        out.append({"id": cid, "category": cat, "input": " → ".join(turns), "intent": r.get("intent"),
                    "tasks": [(t["title"], t["deadline"]) for t in r.get("tasks", [])], "verdict": verdict, "why": why,
                    "seconds": time.perf_counter() - start})
    return out


def run_public() -> list[dict]:
    today = date.today()
    out = []
    sent = []
    for cid, cat, turns, spec in CASES:
        sid, r, err = None, {}, ""
        start = time.perf_counter()
        for message in turns:
            while len(sent) >= 7 and time.time() - sent[-7] < 10.5:  # at most 7 requests in any 10.5 s
                time.sleep(0.2)
            sent.append(time.time())
            req = urllib.request.Request(PUBLIC + "/api/chat", json.dumps({"message": message, "session_id": sid}).encode(),
                                         {"Content-Type": "application/json", "User-Agent": "stability-eval"})
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    r = json.loads(resp.read())
                    sid = r.get("session_id")
            except (urllib.error.URLError, OSError) as exc:
                err = f"HTTP error: {exc}"
                break
        elapsed = time.perf_counter() - start
        verdict, why = ("wrong", err) if err else judge(spec, r, today)
        out.append({"id": cid, "category": cat, "input": " → ".join(turns), "intent": r.get("intent"),
                    "tasks": [(t["title"], t["deadline"], t.get("source")) for t in r.get("tasks", [])],
                    "verdict": verdict, "why": why, "seconds": elapsed})
        if sid:
            sent.append(time.time())
            urllib.request.urlopen(urllib.request.Request(PUBLIC + "/api/reset", json.dumps({"session_id": sid}).encode(),
                                                          {"Content-Type": "application/json", "User-Agent": "stability-eval"}), timeout=30).close()
    return out


def summary(rows: list[dict]) -> dict:
    c = Counter(r["verdict"] for r in rows)
    by_cat: dict[str, Counter] = {}
    for r in rows:
        by_cat.setdefault(r["category"], Counter())[r["verdict"]] += 1
    return {"correct": c["correct"], "safe": c["safe miss"], "wrong": c["wrong"], "by_cat": {k: dict(v) for k, v in by_cat.items()}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    runs = {"local (rules path)": run_local()}
    if args.public:
        runs["public site (rules + AI model)"] = run_public()
    md = [f"# Stability for first-time users — version `{commit}`", "", f"100 uses, run {date.today()}. Expected behaviour written before running.", ""]
    data = {"version": commit, "runs": {}}
    for name, rows in runs.items():
        s = summary(rows)
        data["runs"][name] = {"summary": s, "rows": rows}
        md += [f"## {name}", "", f"**Correct {s['correct']}/100 · safe miss {s['safe']}/100 · wrong {s['wrong']}/100**", "",
               "| Category | Correct | Safe miss | Wrong |", "|---|---|---|---|"]
        md += [f"| {k} | {v.get('correct', 0)} | {v.get('safe miss', 0)} | {v.get('wrong', 0)} |" for k, v in s["by_cat"].items()]
        md += ["", "| ID | Input | Intent | Tasks | Verdict | Why |", "|---|---|---|---|---|---|"]
        md += [f"| {r['id']} | {r['input'][:70]} | {r['intent']} | {'; '.join(str(t[0]) + ' ' + str(t[1]) for t in r['tasks'])[:60]} | {r['verdict']} | {r['why'][:80]} |"
               for r in rows if r["verdict"] != "correct"]
        md.append("")
        print(f"{name}: correct {s['correct']}, safe miss {s['safe']}, wrong {s['wrong']}")
    out = ROOT / "eval" / "results" / f"stability-{commit}"
    out.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Results: {out.with_suffix('.md').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
