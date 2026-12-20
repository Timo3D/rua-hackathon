# Lift the T-wrench and return it

This is a supervised demo for host2-robot20. The driver steers into position using live video. The program remembers both poses directly from the robot and reuses them for one lift and return. It never converts image pixels to motor coordinates. It needs no OpenAI key.

Run `uv run --frozen wrench.py` here to check both streams and arm state without taking control. Frame intervals and local processing times exclude capture, network transit and motor delays. The overhead camera should show a portrait view with the wrench in the right half of the table. The red badge detector handles diagonal orientations. A covered or ambiguous badge can still prevent detection.

## Short arc at the current spot

The driver can use **Wrench Same Spot.command** when the wrist camera blocks the overhead camera's view of the wrench. Both feeds must remain live. This mode checks the red badge at the wrist and needs no table tape. Run `uv run --frozen same_spot.py` to check reach and compilation without sending motion.

1. Grip the black handle, never the metal stem. Lay the wrench with the handle bar pointing straight at the arm and the stem off to one side, about 30 cm from the base or closer. Use Skyfall to lower the open fingers straight down around the half of the handle nearest the arm. The red badge must show just beyond the fingertips in the wrist view, square to the image. Release control. Leave everyone and all loose cables clear of the path.
2. Type `grasp` in the driver terminal to capture the measured pose and check a short arc with 3° of wrist tilt and a 20 mm rise. The program saves the measured pose and controller targets separately. It uses the small difference between measured and commanded angles at rest to estimate the lift target. Actual deflection can change under load.
3. With the cutoff accessible, the driver can type `LIFT` to close, lift, reverse to the original holding target and reopen. There is no final retreat. The operator must observe the pickup and release. A camera or position error can stop the sequence with the jaws closed. Never reach in to correct a powered arm.

### Why the handle

In run 15 the jaws held the smooth metal collar. The wrist frames show the handle swinging down and the stem sliding through the fingers within a second of the lift, with the jaw reading unchanged at 0.132. Two fingers on a round shaft cannot stop the wrench turning about the line between them, and the weight sits in the handle.

### Full-height lift and short gaps

`uv run --frozen python same_spot.py --full` previews a 74 mm rise without motion. From a straight-down grasp 31 cm out, the arm needs about 14° of forward tilt at the top, which is close to the 15° the search allows. A grasp further out can fail the preview. Move the wrench closer.

On 20 December at 13:27, a 90-second read-only sample saw three wrist video gaps of 0.77 to 0.89 s and arm feedback up to 0.94 s old. Overhead video had no gap. By default each of these stops the arm, and a stop in mid-air can cost the grip. The driver can add `--gap-tolerance 1.0` to ride through gaps up to that length during motion only. Longer gaps, a moved badge, a changed jaw width or a tool off its path still stop the arm. Teaching and the `LIFT` confirmation stay strict. Without the option nothing changes.

From the hackathon folder, run `./"Wrench Lift.command" --check 30` for a 30-second read-only test. The arm can stay disabled. The check reports stale feedback, fault samples and video gaps of 400 ms or longer. A recovered interruption still fails the test. Repeated controller faults need attention from the on-site operator.

Use `./"Wrench Lift.command" --wait` to wait for six consecutive seconds of fresh readings without joining a session. A transient dropout restarts this timer. The command exits when it succeeds. Ctrl+C cancels the wait.

## Driver run

1. Open **Start Skyfall.command** in the hackathon folder. Keep the private browser link local. Check both camera views, confirm sole control, clear the path and keep the hardware cutoff within reach. Only the designated driver should enable the arm. Space or Escape in the Skyfall window requests a stop. A software stop can be delayed.
2. Open **Wrench Lift.command** or run `uv run --frozen wrench.py --drive`. Wait for six consecutive seconds of fresh readings. If the terminal says the motors are off, type `CHECK` only once the driver has enabled the arm and it is holding. Keep Skyfall visible. Position the open jaws a short lift directly above the handle, clear of the stem. Release control in Skyfall, then type `hover` in the wrench terminal.
3. Guide the open jaws down to surround the handle, leaving the logo visible from above. Keep the same jaw opening. Release control again, then type `grasp`. The script saves the two readings to a new timestamped JSON file in `poses/`. No other user should move the arm during this procedure.
4. Check the full path, including the return. Joint moves can curve. If the position is wrong, quit and teach again. Type `LIFT` only when ready. The program closes, lifts, lowers to the same grasp pose, reopens and retreats to hover. It leaves the arm powered. Use the event's shutdown procedure when finished.
5. Verify that the wrench actually lifted, that it is back in its outline and that the jaws are clear. Log the result in `logs/runs.csv`.

## What the cameras check

The red label must be visible from the wrist before the jaws close. After closing, the program records the label position relative to the fingers. While the arm carries the wrench, three consecutive missing or displaced readings cause a stop request. The displacement limit is 16 pixels at a wrist image width of 320 pixels. The code also waits for new, stable frames after closing, lifting and lowering. These checks can reject a slipping grasp even when the reported jaw width stays constant. They cannot prove the wrench cleared the table.

The one-off **Wrench 20mm Test.command** used a measured open grasp and a projected point 20 mm above it. That pose is retired after [run 10](../../logs/wrench-inspection.md). The old launcher exits before connecting. Use the two-pose procedure above for a fresh setup.

## When a reading drops out

- During teaching, wait for the prompt and repeat the affected pose. A changed arm revision or active safety interlock requires a fresh inspection.
- Before the lift, the terminal waits for another six continuous seconds of fresh readings. If the connection drops at the confirmation prompt, the old confirmation expires. Type `RETRY` to recheck, then inspect the jaws and path again before a new `LIFT`. Return cancels.
- During motion, the routine requests a stop on lost feedback or stale video. It never retries a movement. Stay clear of the arm and the drop area. A stop can reduce the squeeze even with the motors enabled. A steady jaw reading cannot confirm grip. Have the operator check the setup before teaching a fresh grasp. Closing the relay or the terminal does not guarantee a stop.
- After retreat, the routine allows up to three seconds for a stable overhead view. Verify the result by eye. Grip width alone cannot prove the wrench lifted.

## Offline checks

Run `uv run --frozen python -m unittest`. These tests use synthetic images and a fake arm. They do not establish hardware performance.

## MuJoCo test on 20 December 2026

The [simulation trace](wrench_simulation.csv) records the virtual tool and jaw positions at 10 Hz. The fixture used a free T-shaped body made of two boxes with a combined mass of 54 g. The test supplied synthetic camera readings to the routine and checked the actual simulated object position independently. The empty-grip test prevented a lift. A grasp at the stem failed to lift the body and blocked release. Moving the grasp along the handle cleared the stem. Two runs then raised the body by about 59 mm and returned it within 2 mm of its starting position. These figures apply only to this fixture. Do not transfer simulated coordinates to the physical arm.
