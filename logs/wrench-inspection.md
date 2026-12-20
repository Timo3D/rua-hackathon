# T-wrench test and inspection

20 December 2026, Singapore time. Runs 10 and 11 on host2-robot20.

| Time | Observation |
|---|---|
| 12:53:18 | The driver started the test. Jaw opening went from 0.990 to about 0.137. |
| 12:53:24 | The measured tool height reached 36.9 mm from 29.7 mm. The target was 49.7 mm. The script rejected the endpoint and RUA confirmed stop. The driver saw the wrench still in contact with the table. The program did not lower, release or retreat. |
| 12:55 | The driver reported loss of holding force. The state samples still showed `holding`. The cause remains unresolved. |
| 12:56:29 | The overhead view showed a hand on the arm during inspection. The tool reached about 63 mm and the wrench remained in the outline. The red label moved about 80 pixels relative to the wrist camera despite a nearly constant jaw reading of 0.136. |
| After inspection | The driver reported that the operator cleared another supervised test. The old grasp is retired. Use fresh poses. |

Two controller traces span 12:52:56.627 through 12:56:56.607. They contain 12,000 samples with no recorded feedback fault. The joint targets remained fixed after the lift. The fourth temperature channel read 35 °C, 95 °C and 35 °C across three consecutive samples at 12:53:24.447. The isolated spike does not establish overheating. Controller telemetry alone cannot establish whether the motors maintained torque throughout.

The updated program checks for the wrench moving relative to the fingers. Replaying the wrist images from inspection triggered the check. A powered pickup with this check has yet to be verified.

## Higher lift and dropped wrench

The driver estimated the wrench mass at 100 g and confirmed that it lifted and fell onto the table. The arm never completed a controlled return. Both saved poses from these attempts have been retired.

| Local time | Run | What was observed |
|---|---|---|
| 13:09:05–13:09:12 | 14 | Tool height rose from 22.1 to 36.5 mm. The program reported stale arm feedback and requested a stop. The driver saw one end of the wrench still on the table. |
| 13:13:35–13:13:36 | 15 | The driver initiated a higher arc from the interrupted hold. The wrist badge moved relative to the jaws. The check stopped the arm at 66.1 mm, short of the projected 96.6 mm. |
| 13:13:41–13:13:45 | 15 | With the tool stationary and the jaw reading about 0.132, the badge moved substantially again. The gripper received no release command. The operator reported a loss of grip. |

The 44 mm total rise is the change in reported tool height. Neither camera measured the height of the wrench above the table.

### Power and squeeze

Of 550 controller samples from 13:13:35 through 13:13:45, 546 reported 11.8–11.9 V on the gripper channel. Four readings were between 10.8 and 11.1 V. There were no reported feedback faults. The [SO-101 driver](https://github.com/Hebbian-Robotics/so101/blob/cebc667f5c8df182d08f248ce0760b8e4e2e71a0/runtime/src/driver/servos.rs#L90-L98) lists the gripper after the five arm motors. [Effort readings cover the arm joints](https://github.com/Hebbian-Robotics/so101/blob/cebc667f5c8df182d08f248ce0760b8e4e2e71a0/runtime/src/driver/servos.rs#L393-L409). These data cannot establish how much gripping force was present.

The server reported RUA 0.3.0 at commit e355e7e. The corresponding [contact controller](https://github.com/Hebbian-Robotics/rua/blob/e355e7e63ba29861c4d5cf6b7386dd0fd6083b11/controller/src/gripper.rs#L107-L149) retains a small closing offset on contact. [Stop includes the jaws](https://github.com/Hebbian-Robotics/rua/blob/e355e7e63ba29861c4d5cf6b7386dd0fd6083b11/controller/src/arm/admission.rs#L415-L426) and [holds the measured position](https://github.com/Hebbian-Robotics/rua/blob/e355e7e63ba29861c4d5cf6b7386dd0fd6083b11/controller/src/control_loop/cycle.rs#L141-L147). This can remove the offset and reduce squeeze. It could explain why resuming from the stopped grasp failed. The trace cannot prove the cause. The deployed motor controller build was not independently verified.

Keep the stop behavior intact. Before another lift, the on-site operator should check the jaw pads, motor torque status and contact behavior using a supported object. Start with a fresh grasp and keep the drop area clear. Do not resume a suspended load after a stop based on jaw width alone.

The local, gitignored folder `recordings/wrench-20261220-1313/` holds the controller trace, sampled state and wrist views for inspection.

## Review of the run 15 frames, 13:40

The four saved wrist frames from 13:13:35 show the cause of the drop. The jaws held the chrome collar at the top of the stem. Over 0.9 s the handle swung down and away, and the stem slid through the fingers until only the bit tip remained between them. The jaw reading stayed at 0.132 throughout, so the jaws did not open. The sampled trace agrees: the badge moved 16 pixels during the first 24 mm of the rise and kept moving after the arm stopped.

This points to grip position, not gripper power. Two fingers on a smooth round shaft cannot resist the wrench turning about the line between them, and the weight is in the handle. The next attempt should grip the handle with the bar pointing at the arm. See the [app README](../app/wrench/README.md).

Run 14 was stopped by stale arm feedback, not by the wrench. A 90-second read-only sample at 13:27 with the arm holding found:

| Reading | Result | Stop limit |
|---|---|---|
| Arm feedback age | median 97 ms, worst 938 ms, over the limit 3 times | 600 ms |
| Wrist video gap | median 67 ms, three gaps of 772 to 887 ms | 400 ms |
| Overhead video gap | median 67 ms, worst 208 ms | 400 ms |

At that rate a 12-second lift and return has roughly a one in three chance of a stop that the wrench did not cause. `same_spot.py --gap-tolerance 1.0` is an opt-in for the driver that rides through gaps of that length during motion.

An offline model built from the SO-101 soft-gripper URDF reproduces six saved tool positions to within 0.1 mm. It puts the 74 mm rise from a straight-down grasp 31 cm out at 14° of tilt, with 3.2 mm of sideways drift against the 8 mm limit. A straight-down approach at table height stops being reachable beyond about 31 cm.
