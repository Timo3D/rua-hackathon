# Setup

Source: Hebbian-Robotics/rua v0.2.7 and v0.3.0, plus fixes found while installing on an Apple Silicon Mac on 19 Dec 2026.

## Platforms

The Python SDK ships wheels only for Linux (glibc 2.39+, so Ubuntu 24.04) and macOS 14+ on Apple Silicon. On Windows, use WSL2 with Ubuntu 24.04. The `rua` CLI also has a native Windows zip, and the TypeScript SDK runs on plain Node.

Run `scripts/check-env.sh` to see what's missing.

## Every teammate

- [ ] Tools: uv, Python 3.14 (via uv), Node 24 with pnpm, git, jq.
  - macOS: `brew install uv pnpm jq node@24`. Node 24 is keg-only; use `/opt/homebrew/opt/node@24/bin` or `brew link node@24`.
- [ ] On your own laptop, install **RUA 0.3.0 or newer on Python 3.14** and sign in to RUA Cloud.
  ```sh
  uv tool install --force --python 3.14 'hebbian-rua>=0.3.0'
  rua auth login
  ```
  Approve the CLI sign-in in your browser using your own RUA Cloud account, even if you're already signed in to the dashboard. If you need an account, ask the organisers for an invite.

  Why 0.3.0: Hebbian's cloud server rejects older clients with "This server requires RUA client 0.3.0 or newer" (seen on 20 Dec).
  Why Python 3.14: on Python 3.12, `import hebbian_rua` crashes with `AttributeError: module 'hebbian_rua.bindings._native' has no attribute 'NativeInteractiveJob'`. The native module doesn't register that class ([python-bindings/src/lib.rs](https://github.com/Hebbian-Robotics/rua/blob/v0.2.7/python-bindings/src/lib.rs)), and Python 3.12 evaluates class annotations eagerly. Python 3.14 evaluates them lazily, which is what the rua repo itself pins.
  If `rua` fails with `No module named 'hebbian_rua'`, a virtual environment is active (its name shows in the prompt). Run `deactivate`, then `hash -r`, and check that `which rua` prints `~/.local/bin/rua`.
- [ ] Same fix in a project: `uv init --python 3.14` before `uv add 'hebbian-rua[openai]>=0.3.0'`.
- [ ] Coding-agent skills, in your project folder: `npx skills add Hebbian-Robotics/rua` (gives Codex `rua-setup`, `rua-cli` and `rua-sdk`).
- [ ] An OpenAI API key with some balance, in `.env`, in case event credits arrive late. Confirm it can call the models in [openai-stack.md](openai-stack.md).
- [ ] Accounts: GitHub, a YouTube channel that can publish public videos, LinkedIn and X.

## On the day: connect to the assigned arm

Complete the [per-laptop sign-in](#every-teammate) above first.

```sh
rua arms robots                # find your robot ID
rua select ROBOT_ID && rua state
export RUA_API_URL='API_URL_FROM_SIGN_IN' RUA_ROBOT=ROBOT_ID
export RUA_API_TOKEN="$(rua auth token --api-url "$RUA_API_URL" | jq -er '.access_token')"
rua camera invite overhead --robot ROBOT_ID   # open the link on a phone, tap Start streaming
```

- All four laptops can connect to the same robot and share one session.
- Tokens from `rua auth token` expire. Fetch a fresh one before each run, or create a longer-lived key: `rua auth keys create --label demo --scope control`. Put it in `.env`, never in the repo.

### Our robot

| | |
|---|---|
| Location name | `host2-robot20` |
| Robot ID | `5f568422-444e-4c82-bfcd-238810552b3a` |
| Arm name (use in commands and the SDK) | `host2-robot2-arm1` (in the sim it was `arm`) |
| Cameras | `host2_arm20_wrist` (wrist), `overhead` (USB webcam streamed from Tim's laptop browser) |
| Controller | A Raspberry Pi next to the arm, run by the organisers. Don't reconfigure it. |

The arm shows as offline with "No feedback from the arm yet" until the Pi's controller is connected. Check the Pi's power and network, the arm's USB cable to the Pi, and the servo power supply, then ask an organiser. On 20 Dec it kept dropping because of a power problem, fixed by the organisers at about 11:35. Every session that ended early that morning had the reason `controller_offline` (see `rua session list`); multiple users weren't the cause. Run `scripts/arm-watch.sh` to log drops without connecting.

### Overhead camera

The overhead camera is a USB webcam plugged into a laptop and streamed through RUA Cloud, so teammates on any network can use it by name (`overhead`).

1. Plug the webcam straight into the laptop, not through an unpowered hub. Check macOS lists it: `system_profiler SPCameraDataType` should show "USB CAMERA".
2. Run `rua auth login`. Publishing cameras needs a browser sign-in; the control API key is refused ("Sign in to manage recordings or publish cameras").
3. Run `rua camera invite overhead`, open the printed link on that laptop, select **Start streaming**, and choose **USB CAMERA**.
4. Check from any laptop: `rua camera list`, then `rua camera snapshot overhead --out overhead.jpg`.

Keep the laptop awake and the tab in front. The invite link is a one-hour publishing credential: don't share it or commit it. If the stream stops, reopen the original link or create a new invite. Snapshots arrive at 320×180, so use large, high-contrast items.
