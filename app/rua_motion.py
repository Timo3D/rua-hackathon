"""Driver-started CLI session on the configured RUA Cloud arm."""

import asyncio
import json
import os
import time

import numpy as np

from app.feeds import API, ARM, CLI, ROBOT
from app.restore import Pause


def close_contact(stderr):
    """Only accept an explicit stopped-short gripper record on the close job."""
    try:
        error = json.loads(stderr)["error"]
        record = error["record"]
        [[item]] = record["steps"]
        completion = item["record"]["phase"]["completion"]
        return (
            error["kind"] == "incomplete"
            and item["arm"] == ARM
            and completion["outcome"] == "stopped_short"
            and completion["gripper"]["kind"] == "stopped_short"
        )
    except (KeyError, TypeError, ValueError):
        return False


class Arm:
    def __init__(self, monitor):
        self.env = dict(os.environ, RUA_API_URL=API, RUA_ROBOT=ROBOT)
        self.monitor = monitor
        self.revision = None
        self.connected = False

    async def cli(self, *args, body=None, timeout=12, closing=False):
        process = await asyncio.create_subprocess_exec(
            CLI,
            *args,
            env=self.env,
            stdin=asyncio.subprocess.PIPE if body else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(timeout):
                pending = asyncio.create_task(process.communicate(body))
                while not pending.done():
                    if body:
                        self.monitor()
                    await asyncio.sleep(0.05)
                output, stderr = pending.result()
        except BaseException:
            if process.returncode is None:
                process.kill()
            await process.wait()
            await asyncio.gather(pending, return_exceptions=True)
            raise
        if process.returncode:
            if closing and close_contact(stderr):
                return
            raise Pause(f"RUA {args[0]} failed (exit {process.returncode})")
        return output

    async def read(self):
        state = json.loads(await self.cli("state", "--raw"))
        arms = state["arms"]
        if len(arms) != 1 or arms[0]["arm"] != ARM:
            raise Pause("Unexpected arm")
        a = arms[0]
        if (
            a.get("active_trip")
            or a.get("fault")
            or a.get("interlocks")
            or a["mode"] != "holding"
            or abs(time.time_ns() - int(a["sampled_unix_nano"])) > 3_000_000_000
        ):
            raise Pause("Arm must be holding with fresh, fault-free feedback")
        if self.revision is not None and self.revision != a["revision"]:
            raise Pause("Arm revision changed")
        self.revision = a["revision"]
        self.opening = float(a["gripper_opening"])
        self.commanded = a.get("commanded_joints")
        q = np.array(a["measured_joints"], float)
        if q.shape != (5,) or not np.isfinite(q).all():
            raise Pause("Invalid arm feedback")
        return q

    async def connect(self):
        await self.cli("connect", "--no-record")
        await self.read()
        self.connected = True

    async def job(self, label, steps, *, closing=False):
        if not self.connected or not steps:
            raise Pause("No driver session or empty trajectory")
        if closing and steps != [{"gripper_opening": 0}]:
            raise Pause("Unexpected close command")
        self.monitor()
        body = json.dumps(
            {"steps": [{"arms": {ARM: step}} for step in steps]}, allow_nan=False
        ).encode()
        try:
            await self.cli(
                "--raw",
                "job",
                "run",
                "-",
                "--expected-revision",
                f"{ARM}={self.revision}",
                "--purpose",
                "Restore " + label,
                body=body,
                timeout=90,
                closing=closing,
            )
            await asyncio.sleep(0.45)
            actual = await self.read()
            self.monitor()
            goals = [s["goal"]["joints_degrees"] for s in steps if "goal" in s]
            if goals and np.max(abs(np.degrees(actual) - goals[-1])) > 3:
                raise Pause("Arm deviated from requested endpoint")
            return actual
        except BaseException:
            print("Requesting RUA stop. Driver must verify the arm.", flush=True)
            await self.cli("stop", timeout=6)
            raise
