"""Run one driver-confirmed 20 mm test from a saved, open-jaw grasp."""

import asyncio
import json
import math
import sys

from vision import ARM, ROBOT
from wrench import POSES, confirm_lift, cycle, observations, require, validate


def inspect_plan(plan):
    validate(plan)
    require(plan["robot"] == ROBOT and plan["arm"] == ARM, "Wrong robot")
    grasp, hover = plan["grasp"], plan["hover"]
    target = list(grasp["tool_position_mm"])
    target[2] += 20
    require(math.dist(target, hover["tool_position_mm"]) < 0.5, "Incorrect lift")
    require(0.4 < grasp["opening"] <= 1, "Invalid opening")
    require(
        max(
            abs(g - h) for g, h in zip(grasp["joints_degrees"], hover["joints_degrees"])
        )
        < 10,
        "Unexpected configuration change",
    )


async def run(name):
    require(sys.stdin.isatty(), "Use the driver terminal")
    require(
        name.isascii() and name.replace("-", "").isdigit(), "Invalid pose identifier"
    )
    plan = json.loads((POSES / f"wrench-{name}.json").read_text())
    inspect_plan(plan)
    print("20 mm wrench test | driver only")
    print("Leave the jaws open. Release Skyfall control. Keep the cutoff within reach.")
    print("Check the path of both fingers, including clearance above the tape roll.")
    print(
        "Press Return at the prompt to cancel. There is no automatic retry of motion.",
        flush=True,
    )
    async with observations(True) as (server, arm, feeds):
        await confirm_lift(arm, feeds, plan)
        async with server.session(client="Wrench driver"):
            await cycle(arm, feeds, plan)


if __name__ == "__main__":
    try:
        asyncio.run(run(sys.argv[1]))
    except (OSError, RuntimeError) as error:
        sys.exit(str(error) or "Connection interrupted. Inspect the arm.")
