# Guide for coding agents

This repo is the team's single source of truth for a one-day robotics hackathon (Hebbian RUA x OpenAI, 20 Dec 2026). Read [README.md](README.md) first.

- Decisions are in `docs/decisions.md`. Follow them, and don't reverse one without the team adding a new entry.
- Model calls are OpenAI only ([docs/openai-stack.md](docs/openai-stack.md)).
- RUA usage: [docs/rua-cheatsheet.md](docs/rua-cheatsheet.md). Use `hebbian-rua>=0.3.0` on Python 3.14 (Hebbian's cloud server rejects older clients).
- Camera-derived pickup targets are allowed. Use a measured hardware calibration for the current camera pose and workspace. Keep taught home poses in `poses/`.
- Never write keys or tokens into files other than `.env`. Never commit `.env`.
- Never send motion to the real arm on your own initiative; a human driver does that.
