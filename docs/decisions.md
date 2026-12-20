# Decision log

Newest first. One entry per decision: what we decided, why, and who. If we reverse a decision, add a new entry rather than editing the old one.

Template:

```
## YYYY-MM-DD HH:MM — Short title
**Decision:** …
**Why:** …
**Alternatives considered:** …
**Who:** …
```

---

## 2026-12-20 — Table-cleaning assistant, Tier 1 MVP
**Decision:** Build the table-cleaning assistant. The MVP is a staged table cleanup guided by a reference photo. [Tiers 2–5](ideas.md#feature-tiers) are stretch goals.
**Why:** The first tier gives the team a concrete, demonstrable baseline, while the remaining tiers define a clear path for interaction and autonomy.
**Who:** Team

## 2026-12-19 — Use only OpenAI models and tools
**Decision:** All model calls go to OpenAI. Prefer low-latency options.
**Why:** It's an OpenAI co-hosted event, and the team wants a fast, conversational demo.
**Who:** Team

## 2026-12-19 — Skydive is out; use GPT-Live-1.2 and the Ultrafast tier instead
**Decision:** Don't plan around Skydive.
**Why:** Skydive (released 14 Dec) is a mode in the ChatGPT desktop app with no API, so it can't drive the arm. The developer-facing low-latency options are GPT-Live-1.2 and `service_tier: "ultrafast"`. Details in [openai-stack.md](openai-stack.md).
**Who:** Tim

## 2026-12-19 — One GitHub repo is the single source of truth
**Decision:** This repo holds the plan, decisions, poses, run log and submission material.
**Why:** Four people around one arm need one place to look. The repo is also the submission.
**Who:** Tim

## Pending
- Role assignments ([plan.md](plan.md#roles))
- Project name
