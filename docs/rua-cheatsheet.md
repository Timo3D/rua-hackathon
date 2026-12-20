# RUA cheat sheet

From Hebbian-Robotics/rua v0.2.7. The fastest route to a demo is to copy `examples/python/agent_quickstart.py` and change its prompt, tools and cameras. It already handles observation refresh, stale revisions, `task_progress`, `finish` and history.

## How RUA works

| Layer | What it is |
|---|---|
| Agent (System 2) | Our loop and an OpenAI model. Sees text state and camera JPEGs, calls robot tools |
| Runtime (System 1) | The RUA server. Compiles each request into an immutable job, checks every step against live arm feedback, records a trace |
| Controller (System 0) | Motor loop on the SO-101 servos, or MuJoCo |

**What the safety layer does not do.** It enforces joint limits, self-collision and a table-plane guard. It can't see objects or people, and a stopped gripper does not prove a secure grasp. Our prompt and cameras must cover that.

## Tools the model gets

Units are millimetres and degrees.

| Tool | What it does |
|---|---|
| `run_job` | Ordered steps: a move (pose or joint goal, optional waypoints and timing), a gripper opening (0 closed, 1 open), or a rehome |
| `preview_pose` | Checks reachability without moving. Returns the projected pose, errors and reachable jaw yaws |
| `observe_robot` | Fresh state plus camera images, or sampled images from the last job |
| `stop` | Brakes and holds. Does not end the run |
| `rehome` | Opens the gripper and returns to the pose recorded at enable |

The reference agents add `finish` and `task_progress`.

**Outcomes to handle:**
- `completed`.
- `limited`: the arm went to an adjusted target. Read `pose_limited.advice` and replan.
- `stopped_short`: usually contact.
- Refused. A command based on stale state is refused with `stale_revision`.

## Frames and units

- World frame: +X forward, +Y left, +Z up. Get real geometry and camera names with `rua describe`.
- Tools, CLI and job JSON use mm and degrees (`position_mm`, `joints_degrees`, `jaw_yaw_degrees`). Direct SDK calls use metres and radians: `position_metres([200, 0, 100], unit="mm")`, `angular_radians(90, unit="deg")`.
- Joints: `shoulder_pan`, `shoulder_lift`, `elbow_flex`, `wrist_flex`, `wrist_roll`; the gripper is separate.
- Orientation: `approach` is down, forward or a vector. For down, jaw yaw 0 closes along world X and 90 along world Y.

## CLI

```sh
rua state                      # arms, mode, measured joints, tool pose
rua describe                   # geometry, frames, camera names
rua connect                    # before enable or job run (add --no-record on the local sim)
rua enable arm
rua observation --camera wrist --camera overhead --output obs/
echo '{"arm":"arm","poses":[{"pose":{"position_mm":[200,0,80],"orientation":{"approach":"down","jaw_yaw_degrees":90}}}]}' | rua preview-pose -
rua job run steps.json --purpose "Table cleanup rehearsal" --camera wrist
rua stop arm                   # brake and hold
rua disable arm                # goes home, then torque off
rua disconnect
```

A pose goal must include an orientation. See [`sim/steps.json`](../sim/steps.json) for a job that completes in the sim.

Exit codes: 0 completed, 1 refused or incomplete, 2 bad input, 3 connection failure.

## Python, scripted motion

```python
from hebbian_rua import RuaClient
from hebbian_rua.client.contract.server_api import JobGripper, JobJointsGoal, JobMove

async with RuaClient() as server, server.session(record=False):
    arm = server.arm("arm")
    await arm.enable()
    s = await arm.state()   # s.mode, s.measured_joints, s.tool.position, s.gripper_opening
    await arm.run_job([JobMove(goal=JobJointsGoal(joints=[0.3, -0.5, 0.5, 0.9, 0]))], purpose="Look left")
    await arm.run_job([JobGripper(gripper_opening=1.0)], purpose="Open")
    jpeg = (await server.camera_jpeg("wrist")).jpeg
    await arm.disable()
```

Use `arm.preview_poses([...])` before a pose move. A `JobRunCompleted` phase means success.

## Python, the LLM loop

```python
from openai import AsyncOpenAI
from hebbian_rua import RobotTools, filter_job_actions
from hebbian_rua.client.llm.openai import OpenAIRobotTools

robot = RobotTools(server, "arm", optional_cameras=["wrist", "overhead"]).map_tools(
    filter_job_actions(lambda a: a != "joints"))   # Cartesian only, like the reference agents
tools = OpenAIRobotTools(robot)
obs = await tools.observe(wait_for_recovery=True)
resp = await client.responses.create(model="gpt-6.3-astra",
    instructions=PROMPT + json.dumps(await robot.context()),
    tools=tools.tools, input=[{"role": "user", "content": task}, obs.message],
    context_management=[{"type": "compaction"}], store=True)
turn = await tools.execute(resp, expected_revisions=obs.revisions, include_model_output=False)
# next turn: input=turn.messages (+ fresh observation), previous_response_id=resp.id; stop on turn.should_stop
```

**Custom tools** (speak, play_sound and so on):
1. Subclass `RobotTools`.
2. Append a `RobotToolSpec(name, description, parameters_schema)` to `tools`.
3. Handle that name in `execute` before calling `super().execute`.

This follows the quickstart's `AgentRobotTools`.

## Real-time control

Use `async with server.arm("arm").interactive_job() as job:`, then:
- `await job.update(LivePose(...))` for each new target. Only the newest target is kept.
- `await job.hold()` between gestures.

This is the route for teleop, gestures or tracking. On Python 3.12 this class fails to import; use 3.14 ([setup.md](setup.md)).

## Gotchas

- **A straight-down approach only works low.** At x = 200 mm in the sim, z = 60 and 80 mm worked. z = 100 and 150 mm hit a joint limit, and the limited move to z = 150 went to z = 83 instead. Preview first.
- **`stopped_short` on a gripper close usually means contact,** not a secure grasp. Check with the wrist camera or a small test lift.
- **Pose goals follow a joint-space path, not a straight line.** Use separate approach, descend and lift steps near objects.
- **Camera frames and state aren't time-synchronised.** Observe again after motion before deciding.
- **Vision calls with default reasoning can take tens of seconds.** Use low reasoning effort for perception-only calls.
