# Table-cleaning assistant day plan

Sunday 20 Dec 2026, Lorong AI @ One-North.

## Fixed times

| Time | What |
|---|---|
| 9:00 | Registration |
| 10:00 | Organisers' briefing. Ask the [briefing questions](#ask-at-the-briefing) |
| 10:30 | Hacking starts |
| 15:00 | **Feature freeze.** After this, only changes that make the demo more reliable |
| 15:30 | Clean full run recorded on a phone, as the backup demo |
| 16:15 | Video uploaded to YouTube (HD processing takes a while) |
| 16:45 | Submit every link on the organisers' form |
| 17:00 | **Hard stop.** Repo public and complete |
| 17:00–18:00 | Rehearse the pitch twice |
| 18:00 | Pitches (top 5: 3 minutes plus 2 minutes of Q&A) |

If a checkpoint slips by more than 30 minutes, cut scope. Don't move the 3 PM freeze.

## Roles

Split by layer so four people can work in parallel around one arm. Put names in when agreed.

| Role | Name | Owns | During the build | Ships by 5 PM |
|---|---|---|---|---|
| Robot lead | _TBD_ | The arm and the scene | Tapes the layout, teaches poses, writes job steps and checks, keeps a hand near stop | `poses/` and `logs/runs.csv` |
| Agent lead | _TBD_ | The OpenAI loop | Prompt, custom tools, perception calls, voice in and out | Agent code in `app/` |
| Experience lead | _TBD_ | What the audience sees | Demo screen with live camera and the agent's reasoning, props, the reveal | Demo screen and props |
| Story lead | _TBD_ | Video, posts, pitch, the clock | Films b-roll all day, drafts README and posts, counts successful runs, calls each checkpoint | Video, posts, one-liner, pitch |

## Rules for the day

- **One driver at a time.** Agree who sends motion. Everyone else uses read-only calls (`rua state`, `rua observation`, `rua preview-pose`) or the simulator.
- **Tape everything.** Mark object spots, the device mount and the arm base. A bumped camera broke last edition's vision calibration mid-afternoon.
- **Log every run** in [logs/runs.csv](../logs/runs.csv). "9 of our last 10 runs worked" answers the reliability criterion directly.
- **Freeze at 3 PM.**
- **Back up the demo** with a phone recording by 3:30 PM.
- **Push hourly.**
- **Keep the arm awake.** Turn off laptop sleep. Sessions end after 30 minutes idle, and a sleeping laptop is dropped after 30 seconds.

## Ask at the briefing

Write the answers here as soon as you hear them.

| Question | Answer |
|---|---|
| Which cameras come with the arm? Can we add a USB webcam or phone camera? | |
| Is the arm calibrated, and is the table height set in its profile? | |
| Can we move the arm or its base clamp? | |
| How do we get the OpenAI credits? | |
| Submission form link? | |
| Is the 1-minute video limit strict? | |

## Biggest risks

Precise grasping, a bumped camera, and running out of time for the video. Lessons from the first edition:

- Trust the measured pose, not the commanded one. The real SO-101 sags 4 to 10 mm in z.
- Hand-teach poses where vision is too coarse. Vision-to-millimetre mapping was off by 25 to 50 mm once a camera moved.
- Put a check after every phase, and hold the object rather than drop it when a check fails.
- Turn off long model thinking for perception calls (it cut latency from 14–23 s to 3–5 s).

## Tonight (19 Dec)

- [ ] Every laptop: tools installed ([setup](setup.md))
- [x] One person: sim run end to end ([sim](sim.md)). Remaining: OpenAI agent with a key
- [x] Choose the [table-cleaning MVP](ideas.md) and record it in [decisions](decisions.md)
- [ ] Mark two item positions and the clearing tray. Take a reference photo with just the item to keep.
- [ ] Assign roles (table above)
- [ ] GitHub repo (this one), YouTube channel that can publish, draft posts
- [ ] Pack: laptops, chargers, power strip, phone tripod or clamp, USB webcam if you have one, tape, coloured stickers, props
