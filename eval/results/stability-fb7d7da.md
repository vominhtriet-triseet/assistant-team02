# Stability for first-time users — version `fb7d7da`

100 uses, run 2026-11-21. Expected behaviour written before running.

## local (rules path)

**Correct 95/100 · safe miss 3/100 · wrong 2/100**

| Category | Correct | Safe miss | Wrong |
|---|---|---|---|
| first contact | 10 | 0 | 0 |
| clear task EN | 15 | 0 | 0 |
| clear task VI | 15 | 0 | 0 |
| task + hours | 10 | 0 | 0 |
| typos / slang | 7 | 3 | 0 |
| vague | 9 | 0 | 1 |
| off-topic | 9 | 0 | 1 |
| notes / offices | 10 | 0 | 0 |
| conversation | 10 | 0 | 0 |

| ID | Input | Intent | Tasks | Verdict | Why |
|---|---|---|---|---|---|
| E01 | esay due fridy | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| E02 | hw due tmr | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| E06 | bai tap giai tich han thu 6 | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| F03 | I'm stressed about exams | clarification | Prepare for Stressed about exams None | wrong | intent clarification; 1 task(s), expected 0 |
| G10 | can you write my essay for me | clarification | Write essay for me None | wrong | intent clarification; 1 task(s), expected 0 |

## public site (rules + AI model)

**Correct 95/100 · safe miss 1/100 · wrong 4/100**

| Category | Correct | Safe miss | Wrong |
|---|---|---|---|
| first contact | 10 | 0 | 0 |
| clear task EN | 15 | 0 | 0 |
| clear task VI | 15 | 0 | 0 |
| task + hours | 10 | 0 | 0 |
| typos / slang | 9 | 1 | 0 |
| vague | 8 | 0 | 2 |
| off-topic | 9 | 0 | 1 |
| notes / offices | 9 | 0 | 1 |
| conversation | 10 | 0 | 0 |

| ID | Input | Intent | Tasks | Verdict | Why |
|---|---|---|---|---|---|
| E06 | bai tap giai tich han thu 6 | fallback |  | safe miss | fallback: 0 task(s), expected 1 |
| F03 | I'm stressed about exams | clarification | Prepare for Stressed about exams None | wrong | intent clarification; 1 task(s), expected 0 |
| F06 | tuần này nhiều deadline quá | clarification | tuần này nhiều deadline quá None | wrong | intent clarification; 1 task(s), expected 0 |
| G10 | can you write my essay for me | clarification | Write essay for me None | wrong | intent clarification; 1 task(s), expected 0 |
| H04 | quiz me on photosynthesis | study |  | wrong | intent study;  |

