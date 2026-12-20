# Setup

Source: Hebbian-Robotics/rua v0.2.7 and v0.3.0, plus fixes found while installing on an Apple Silicon Mac on 19 Dec 2026.

## Platforms

The Python SDK ships wheels only for Linux (glibc 2.39+, so Ubuntu 24.04) and macOS 14+ on Apple Silicon. On Windows, use WSL2 with Ubuntu 24.04. The `rua` CLI also has a native Windows zip, and the TypeScript SDK runs on plain Node.

Run `scripts/check-env.sh` to see what's missing.

## Every teammate

- [ ] Tools: uv, Python 3.14 (via uv), Node 24 with pnpm, git, jq.
  - macOS: `brew install uv pnpm jq node@24`. Node 24 is keg-only; use `/opt/homebrew/opt/node@24/bin` or `brew link node@24`.
- [ ] The `rua` CLI, **version 0.3.0 or newer, on Python 3.14**:
  ```sh
  uv tool install --force --python 3.14 'hebbian-rua>=0.3.0'
  rua --help
  ```
  Why 0.3.0: Hebbian's cloud server rejects older clients with "This server requires RUA client 0.3.0 or newer" (seen on 20 Dec).
  Why Python 3.14: on Python 3.12, `import hebbian_rua` crashes with `AttributeError: module 'hebbian_rua.bindings._native' has no attribute 'NativeInteractiveJob'`. The native module doesn't register that class ([python-bindings/src/lib.rs](https://github.com/Hebbian-Robotics/rua/blob/v0.2.7/python-bindings/src/lib.rs)), and Python 3.12 evaluates class annotations eagerly. Python 3.14 evaluates them lazily, which is what the rua repo itself pins.
  If `rua` fails with `No module named 'hebbian_rua'`, a virtual environment is active (its name shows in the prompt). Run `deactivate`, then `hash -r`, and check that `which rua` prints `~/.local/bin/rua`.
- [ ] Same fix in a project: `uv init --python 3.14` before `uv add 'hebbian-rua[openai]>=0.3.0'`.
- [ ] Coding-agent skills, in your project folder: `npx skills add Hebbian-Robotics/rua` (gives Codex `rua-setup`, `rua-cli` and `rua-sdk`).
- [ ] An OpenAI API key with some balance, in `.env`, in case event credits arrive late. Confirm it can call the models in [openai-stack.md](openai-stack.md).
- [ ] Accounts: GitHub, a YouTube channel that can publish public videos, LinkedIn and X.

## On the day: connect to the assigned arm

```sh
rua auth login                 # approve in the browser
rua arms robots                # find your robot ID
rua select ROBOT_ID && rua state
export RUA_API_URL='API_URL_FROM_SIGN_IN' RUA_ROBOT=ROBOT_ID
export RUA_API_TOKEN="$(rua auth token --api-url "$RUA_API_URL" | jq -er '.access_token')"
rua camera invite overhead --robot ROBOT_ID   # open the link on a phone, tap Start streaming
```

- All four laptops can connect to the same robot and share one session.
- Tokens from `rua auth token` expire. Fetch a fresh one before each run, or create a longer-lived key: `rua auth keys create --label demo --scope control`. Put it in `.env`, never in the repo.
- `rua auth login` needs an existing Hebbian RUA Cloud account, so it may only work after the organisers invite you. Signing in on the web dashboard doesn't sign in the CLI; each laptop runs `rua auth login` and approves in its own browser.

### Our robot

| | |
|---|---|
| Location name | `host2-robot20` |
| Robot ID | `5f568422-444e-4c82-bfcd-238810552b3a` |
| Arm name (use in commands and the SDK) | `host2-robot2-arm1` (in the sim it was `arm`) |
| Cameras | `host2_arm20_wrist` (wrist) |
| Controller | A Raspberry Pi next to the arm, run by the organisers. Don't reconfigure it. |

The arm shows as offline with "No feedback from the arm yet" until the Pi's controller is connected. Check the Pi's power and network, the arm's USB cable to the Pi, and the servo power supply, then ask an organiser.
