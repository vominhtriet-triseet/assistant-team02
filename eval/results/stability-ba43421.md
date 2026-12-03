# Stability for first-time users — version `ba43421`

100 uses, run 2026-12-04. Expected behaviour written before running.

## local (rules path)

**Correct 97/100 · safe miss 3/100 · wrong 0/100**

| Category | Correct | Safe miss | Wrong |
|---|---|---|---|
| first contact | 10 | 0 | 0 |
| clear task EN | 15 | 0 | 0 |
| clear task VI | 15 | 0 | 0 |
| task + hours | 10 | 0 | 0 |
| typos / slang | 7 | 3 | 0 |
| vague | 10 | 0 | 0 |
| off-topic | 10 | 0 | 0 |
| notes / offices | 10 | 0 | 0 |
| conversation | 10 | 0 | 0 |

| ID | Input | Intent | Tasks | Verdict | Why |
|---|---|---|---|---|---|
| E01 | esay due fridy | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| E02 | hw due tmr | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| E06 | bai tap giai tich han thu 6 | fallback |  | safe miss | fallback: 0 task(s), expected 1 |

