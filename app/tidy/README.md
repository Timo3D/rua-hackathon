# Workbench tidy agent

An OpenAI model plans the real arm's moves through function calls. Double-tap a tool and the arm returns it to its storage place. Tools left untouched on the bench are put away after a set time.

## What is planned and what is taught

- **Planned by the model:** which tool to move, where, in what order, and when to stop. Every arm move comes from a function call the model makes: `pick_up`, `put_down`, `go_home`. There is no scripted sequence behind it, and if the API call fails the arm does not move.
- **Taught by hand:** each tool's storage place and its usual bench spot, recorded with `scripts/record-poses.sh` ([poses](../../poses/README.md)). The functions replay those positions with `scripts/goto.sh`.
- **Found with the camera (optional):** with "find tools with the camera" ticked, the planner gets a picture of the bench and passes the point where it sees the tool. The arm then picks the tool up there, not at its recorded bench spot. See [below](#finding-tools-with-the-camera).
- **Checked by code:** a function call that makes no sense is rejected with the reason, and the model sees it. Examples are picking up while already holding a tool, or going home with a tool in the jaws.

## Triggers

- **Double tap, by camera.** The page runs the hand tracker and double-tap detector from the [simulator dashboard](../../docs/sim.md#double-tap-home-with-a-webcam) (`sim/gesture.mjs`, MediaPipe in the browser). Mark each tool by choosing its name and clicking it in the picture. No picture leaves the computer.
- **Put away button** on a tool's row (or a double-click on the row), for when the camera is not set up. The log records whether a request came from the camera or a click. **Bring out** asks the planner to carry a tool back to the bench. **moved by hand** only corrects what the program believes; the arm does not move.
- **Untouched tools.** With the box ticked, a tool that sits on the bench with no fingertip over it for `--idle` seconds (default 60) is put away. A fingertip over a marked tool, or the row's "touched" button, restarts its timer.
- **Typed instruction**, for example "bring the tape back out".

## Finding tools with the camera

1. Start the camera looking down at the bench. With each tool on its recorded spot, choose its name and click the point on it where the gripper holds it. Three marks tie picture points to table points. Mark again if the camera moves.
2. Tick **find tools with the camera**. From then on each request sends one picture of the bench to OpenAI.
3. Move a tool elsewhere on the bench and double tap it, anywhere in the picture, or press **Put away**. The planner finds it in the picture, the arm picks it up there and returns it to its recorded place.

How it works and where it stops:

- The picture point becomes a table point through a straight-line fit to the marks, so it is only as good as the three clicks, and it assumes the camera looks straight down. The page draws a cross where the planner saw the tool.
- The grip height starts from the height the tool is gripped at in its storage place and follows the slope between the tool's two recorded spots, because the arm's own height reading is not level across the table.
- A point the arm cannot reach is refused and nothing moves.
- The gripper does not turn to match the tool. A long tool such as the screwdriver must lie roughly the way it did when its spot was recorded.
- This goes beyond the rule in [AGENTS.md](../../AGENTS.md) against taking millimetre targets from camera images. It was added at the driver's request and is off unless ticked.

## Run it

Needs Python 3, `jq`, the `rua` CLI, and an OpenAI key as `OPENAI_API_KEY` in the repo's `.env`. For the camera, run `scripts/setup-hand.sh` once. Finding tools with the camera also needs numpy and the arm's URDF from the `rua` checkout next to this repository.

```sh
python3 app/tidy/tidy.py           # dry run: the model plans, the arm does not move
python3 app/tidy/tidy.py --live    # the driver runs this: the arm moves
```

Open http://127.0.0.1:8794/. Before a live run, enable the arm, put each tool on its bench spot and keep hands clear. **STOP** on the page stops the arm where it is. After a stop or a failed step nothing more is sent until someone presses **Resume**.

If the gripper comes down beside a tool the camera found, start with `--shift X,Y`: millimetres added to every camera-found spot, X away from the arm's base and Y to the arm's left (for example `--shift 15,-10`). Checked in a dry run only, not on the arm.

The model defaults to `gpt-6-astra` on the Ultrafast tier, about 3 seconds per planning step on 20 December. `OPENAI_MODEL=gpt-6.3-astra` also works, more slowly.

## Verified so far

On 20 December, in dry-run mode against the live OpenAI API: a double tap, the idle check with one tool touched and two not, a second request refused while the arm was busy, stop and resume, and the page's files being served. With a real picture of the bench and three marks, the planner placed the fill light 2 mm from its recorded spot and the pick was planned there. Not yet verified: any run on the arm, a camera-found pick of a tool that has actually been moved, and the camera double tap in a browser.
