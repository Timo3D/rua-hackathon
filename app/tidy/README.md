# Workbench tidy agent

An OpenAI model plans the real arm's moves through function calls. Double-tap a tool and the arm returns it to its storage place. Tools left untouched on the bench are put away after a set time.

## What is planned and what is taught

- **Planned by the model:** which tool to move, where, in what order, and when to stop. Every arm move comes from a function call the model makes: `pick_up`, `put_down`, `go_home`. There is no scripted sequence behind it, and if the API call fails the arm does not move.
- **Taught by hand:** where things are. Each tool has a bench spot and a storage place, recorded with `scripts/record-poses.sh` ([poses](../../poses/README.md)). The functions replay those positions with `scripts/goto.sh`. The arm does not find tools with a camera, so a tool must be on one of its two recorded spots.
- **Checked by code:** a function call that makes no sense is rejected with the reason, and the model sees it. Examples are picking up while already holding a tool, or going home with a tool in the jaws.

## Triggers

- **Double tap, by camera.** The page runs the hand tracker and double-tap detector from the [simulator dashboard](../../docs/sim.md#double-tap-home-with-a-webcam) (`sim/gesture.mjs`, MediaPipe in the browser). Mark each tool by choosing its name and clicking it in the picture. No picture leaves the computer.
- **Put away button** on a tool's row (or a double-click on the row), for when the camera is not set up. The log records whether a request came from the camera or a click. **Bring out** asks the planner to carry a tool back to the bench. **moved by hand** only corrects what the program believes; the arm does not move.
- **Untouched tools.** With the box ticked, a tool that sits on the bench with no fingertip over it for `--idle` seconds (default 60) is put away. A fingertip over a marked tool, or the row's "touched" button, restarts its timer.
- **Typed instruction**, for example "bring the tape back out".

## Run it

Needs Python 3, `jq`, the `rua` CLI, and an OpenAI key as `OPENAI_API_KEY` in the repo's `.env`. For the camera, run `scripts/setup-hand.sh` once.

```sh
python3 app/tidy/tidy.py           # dry run: the model plans, the arm does not move
python3 app/tidy/tidy.py --live    # the driver runs this: the arm moves
```

Open http://127.0.0.1:8794/. Before a live run, enable the arm, put each tool on its bench spot and keep hands clear. **STOP** on the page stops the arm where it is. After a stop or a failed step nothing more is sent until someone presses **Resume**.

The model defaults to `gpt-6-astra` on the Ultrafast tier, about 3 seconds per planning step on 20 December. `OPENAI_MODEL=gpt-6.3-astra` also works, more slowly.

## Verified so far

On 20 December, in dry-run mode against the live OpenAI API: a double tap, the idle check with one tool touched and two not, a second request refused while the arm was busy, and the page's files being served. Not yet verified: a live run on the arm, and the camera double tap in a browser.
