# Table-cleaning assistant

Show the robot a photo of your tidy table. The goal is to clear the extra item into a tray and leave everything you still need in place.

## The planned demo

1. Start with two items on marked spots. The reference photo shows only the item to keep.
2. An OpenAI model compares the photo with the camera view and identifies the spot to clear.
3. The human driver starts the corresponding RUA job. The SO-101 arm uses taught poses to move the extra item into the tray.
4. Compare the result with the photo. A run succeeds only if the extra item reaches the tray and the other item stays put.

[Five feature tiers](docs/ideas.md#feature-tiers) · [Three-minute pitch](docs/submission.md#three-minute-pitch) · [Run log](logs/runs.csv)

## Team workspace

This repo holds the team's plan, decisions, taught poses, results and submission links for the Hebbian Robotics x OpenAI Physical AI Hackathon, 20 Dec 2026 at Lorong AI @ One-North.

> At 5 PM this repo becomes our public submission. Keep secrets out of it from the first commit (see [Secrets](#secrets)).

## Status

| | |
|---|---|
| MVP | **Tier 1** uses a reference photo to guide cleanup. Tiers 2–5 are stretch goals. |
| Sim rehearsal | Done on Apple Silicon (19 Dec): server, MuJoCo, CLI jobs, cameras. OpenAI agent not yet run |
| Arm on the day | `host2-robot20` on Hebbian RUA Cloud, assigned to our workspace. Details in [docs/setup.md](docs/setup.md#our-robot) |
| Roles | Unassigned. See [docs/plan.md](docs/plan.md#roles) |

Update this table when any of it changes.

## Where things live

| What | Where |
|---|---|
| Day plan, roles, checkpoints, rules | [docs/plan.md](docs/plan.md) |
| Table setup, success criteria and feature tiers | [docs/ideas.md](docs/ideas.md) |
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
