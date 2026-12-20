# Ideas

The team's current project direction is a table-cleaning assistant, with the first tier as the MVP. The earlier painting booth and workbench concepts remain documented below as alternatives considered.

What makes an idea survive the day: the arm needs about 15 mm of accuracy, not 2 mm, and the AI's reasoning is visible on a screen. The SO-101 is a 5-DOF hobby arm with a soft gripper. It sags under load, and camera-to-millimetre mapping drifts when a camera is bumped.

Judging criteria: innovation, reliability, X factor, style.

## A. Painting booth (niche)

The arm paints a portrait of a visitor on an iPad with an Apple Pencil, booth-style.

**Flow**
1. Photograph the visitor.
2. OpenAI image generation turns the photo into a simple, paintable style.
3. Plan 40 to 80 strokes.
4. The arm paints them. Strokes run as RUA jobs with waypoints.
5. The iPad is mirrored to the laptop (QuickTime over USB), so the model sees a pixel-perfect canvas. It critiques its own painting and does a touch-up pass. This step makes it an agent, not a plotter.
6. A GPT-Live persona chats with the sitter throughout, as the artist.

**Why it should be reliable**
- No grasping once the pencil is mounted.
- A flat screen is the easiest calibration there is: hand-teach the four corners, fit a homography and a tilted plane for z.
- The Apple Pencil is active, so it registers on glass. Passive styluses held by a gripper often don't.

**Risks and fixes**
- Arm sag can lift the pencil off the glass mid-stroke. Teach z at each corner, and mount the pencil with a little give (foam or a rubber band) so it can slide.
- Time per portrait. Keep it to 2 or 3 minutes.

**Test tonight**
- [ ] iPad: Settings → Apple Pencil → "Only Draw with Apple Pencil", so the gripper touching the glass never draws
- [ ] Hold the pencil loosely in a clip; check strokes still register through a little wobble
- [ ] iPad mirrors to a Mac over USB in QuickTime (New Movie Recording → choose the iPad)
- [ ] Pick the drawing app and find where its colour swatches sit (the arm can tap them, like dipping a brush)

## B. Workbench assistant (generalist)

For robotics and hardware engineers. The arm watches the bench, works out the activity (for example soldering), brings the tools it needs, puts away the ones it doesn't (no vernier caliper while soldering), and hands over a tool on request.

**Why judges would care:** a real use case, aimed at people like them.

**Risks:** this runs into the day's biggest risk, precise grasping. Tools have odd shapes, the gripper is soft, the SO-101's payload is small, and handing over brings the arm near a person. The safety layer checks joint limits, self-collision and the table plane only; it can't see people or tools.

**Version that could work**
- Three or four light tools, standing upright in taped slots, one hand-taught pose per slot
- A taped handover spot instead of handing to someone's hand
- Vision only for recognising the activity and which slot is empty, never for millimetre positions
- Nothing hot: the arm never touches the soldering iron

## Comparison

Scores are judgement, 1 to 5.

| | Painting booth | Workbench assistant |
|---|---|---|
| Innovation | 4 | 4 |
| Reliability | 4 | 2 (3 if scoped as above) |
| X factor | 5 (a judge gets their own portrait) | 3 |
| Style | 5 | 3 |
| Main risk | Pencil contact under arm sag | Grasping varied tools |

Recommendation from the 19 Dec review: the painting booth.

## C. Table-cleaning assistant (current direction)

The robot arm helps clear a table, starting from a sample image and growing toward interactive, autonomous cleanup.

| Tier | Capability | Scope |
|---|---|---|
| **1 — MVP** | Sample image of the arm cleaning a table | Demonstrate the arm cleaning a staged table setup, with a sample image as the project reference. |
| 2 | Select items through the camera | While the arm is working, signal to the camera which item or area you want cleaned. |
| 3 | Autonomous cleanup | The system recognizes when an item is no longer needed and can be cleared. |
| 4 | Voice updates to table setting | Give real-time spoken updates about the table setup. |
| 5 | Spoken robot responses | Let the arm speak back to the user. |

Build Tier 1 first. Treat Tiers 2–5 as extensions if time allows.
