# RUA hackathon team repo

Our single source of truth for the Hebbian Robotics x OpenAI Physical AI Hackathon, Sunday 20 Dec 2026, at Lorong AI @ One-North.

**The rule: if it isn't in this repo, it isn't decided.** Plans, decisions, taught poses, run results and submission links all live here. Chat is for talking; when something is settled, write it down here and push.

> At 5 PM this repo becomes our public submission. Keep secrets out of it from the first commit (see [Secrets](#secrets)).

## Status

| | |
|---|---|
| Idea | **Table-cleaning assistant. Tier 1 is the MVP; Tiers 2–5 are stretch goals.** See [docs/ideas.md](docs/ideas.md#c-table-cleaning-assistant-current-direction) |
| Sim rehearsal | Done on Apple Silicon (19 Dec): server, MuJoCo, CLI jobs, cameras. OpenAI agent not yet run |
| Arm on the day | `host2-robot20` on Hebbian RUA Cloud, assigned to our workspace. Details in [docs/setup.md](docs/setup.md#our-robot) |
| Roles | Unassigned. See [docs/plan.md](docs/plan.md#roles) |

Update this table when any of it changes.

## Where things live

| What | Where |
|---|---|
| Day plan, roles, checkpoints, rules | [docs/plan.md](docs/plan.md) |
| Ideas and the choice between them | [docs/ideas.md](docs/ideas.md) |
| Every decision, with the reason | [docs/decisions.md](docs/decisions.md) |
| Laptop setup and on-the-day connection | [docs/setup.md](docs/setup.md) |
| Rehearsing in the MuJoCo simulator | [docs/sim.md](docs/sim.md) |
| RUA SDK and CLI cheat sheet | [docs/rua-cheatsheet.md](docs/rua-cheatsheet.md) |
| OpenAI models and low-latency options | [docs/openai-stack.md](docs/openai-stack.md) |
| Live pitch and Q&A | [Three-minute pitch](docs/submission.md#three-minute-pitch) · [Future work](docs/submission.md#future-work) |
| Submission checklist, video and posts | [docs/submission.md](docs/submission.md) |
| Run log (every attempt on the arm) | [logs/runs.csv](logs/runs.csv) |
| Taught poses | [poses/](poses/) |
| Project code | [app/](app/) |
| Sim config and scripts | [sim/](sim/), [scripts/](scripts/) |

## Quick start

Each teammate should run these commands on their own laptop with [uv installed](docs/setup.md#every-teammate). On Windows, use WSL2 with Ubuntu 24.04.

```sh
uv tool install --force --python 3.14 'hebbian-rua>=0.3.0'
rua auth login
```

Approve the CLI sign-in in your browser using your own RUA Cloud account.

Then set up the project locally.

```sh
git clone https://github.com/Timo3D/rua-hackathon.git
cd rua-hackathon
scripts/check-env.sh        # what's missing on this laptop
cp .env.example .env        # then fill in your own keys; never commit .env
```

To rehearse without the arm, see [docs/sim.md](docs/sim.md).

## Secrets

- Keys go in `.env`, which is gitignored. `.env.example` lists the names only.
- Never paste an OpenAI key or RUA token into a doc, an issue or a commit message.
- If a key gets committed, rotate it first, then clean up the history.

## Working agreement

- Push small and often, at least hourly. Pull before you start something.
- Commit to `main` directly today; the repo is small and we're all in one room. Say out loud before you change a shared file such as `poses/` or `app/` entry points.
- Log every arm run in `logs/runs.csv` as it happens, not from memory later.
- Record decisions in `docs/decisions.md` the moment they're made.

---

Built at the Hebbian Robotics x OpenAI Physical AI Hackathon.
