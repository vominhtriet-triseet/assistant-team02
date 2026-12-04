# Load test (burst) — version `81da3ef`

Run 2026-12-04 from the team laptop (Ryzen AI 7 350, 32 GB). Script: `python eval/load_eval.py local|public 100`.
Every request in a burst is released at the same instant (thread barrier). Public site = assistant.triseet.site
(Cloudflare tunnel to the RTX 5070 PC, Ollama qwen3:14b). All test sessions were cleared with /api/reset.

| Target | At once | 200 | Other | p50 ms | max ms |
|---|---|---|---|---|---|
| Local server, chat (rules) | 100 | 100 | 0 | 852 | 1644 |
| Local server, chat (rules), 2nd wave | 100 | 100 | 0 | 833 | 1647 |
| Local server, page | 100 | 100 | 0 | 63 | 111 |
| Public, health | 10 / 20 / 30 / 50 / 75 | all | 0 | | |
| Public, chat (rules) | 10 / 20 / 30 / 50 / 75 | all | 0 | | |
| Public, page | 100 | 99 | 1 x 502 | 3366 | 4105 |
| Public, health | 100 | 96–98 | 2–4 x 502 | 380 | 572 |
| Public, chat (rules) | 100 | 72–80 | 7–20 x 502, 0–21 x 429 (rate limit, error 1015) | 569 | 846 |
| Public, chat (AI path) | 8 | 8 | 0 | 21586 | 30591 |

- 502 comes from Cloudflare (tunnel to origin) and appears only when 100 arrive in the same instant; 75 at once was clean.
- 429 is the Cloudflare rule "8 req / 10 s per IP on /api/chat"; all test traffic came from one IP.
- AI path is serial (one GPU, `_GPU = Semaphore(1)`): replies came 2.6 s apart; the first took 12.5 s (model load).
