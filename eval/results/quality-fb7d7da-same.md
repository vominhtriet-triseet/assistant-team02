# Quality evaluation — version `fb7d7da`

Run 2026-11-21 10:57:27 on one Windows 11 laptop, Python 3.15.0. Server under test in its own process, temporary SQLite file, rules path unless stated.

## 2b. Simulation: 5 concurrent users, the same question

Five users send exactly the same message at the same moment, 10 rounds (50 requests), local server, rules path:

> I have an essay due Friday, about 3 hours, and a quiz on Wednesday. I can study 2 hours on weekdays and I am busy on Thursday.

| Check | Result |
|---|---|
| Requests answered (HTTP 200) | 50/50 |
| Errors | 0 |
| Separate sessions per round (expected 5) | 5, 5, 5, 5, 5, 5, 5, 5, 5, 5 |
| Different answers within a round (expected 1) | 1, 1, 1, 1, 1, 1, 1, 1, 1, 1 |
| Hard-constraint violations | 0 |
| Stored record ≠ reply | 0 |
| Tasks read | Essay, Prepare for Quiz |

| Run | Requests | Mean ms | Min | P50 | P90 | P95 | P99 | Max |
|---|---|---|---|---|---|---|---|---|
| 5 users × 10 rounds | 50 | 115.2 | 18.1 | 97.0 | 192.5 | 292.2 | 320.3 | 320.3 |

**On the public site** (assistant.triseet.site, one round each):

| Question | HTTP codes | Seconds (sorted) | Different answers | Task source |
|---|---|---|---|---|
| Rules question above | 200, 200, 200, 200, 200 | 0.64, 0.65, 0.69, 0.70, 0.74 | 1 | user |
| Message that needs the AI model | 200, 200, 200, 200, 200 | 3.22, 6.12, 8.98, 11.87, 14.82 | 1 | llm |

Model answers: 1 distinct task list(s): hoàn thành bài tập đồ thị và cây nhị phân

