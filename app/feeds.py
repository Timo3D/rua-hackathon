"""Read the two RUA video tracks continuously. No motion commands."""

import asyncio
import json
import logging
import os
import subprocess
import time
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import numpy as np
from livekit import rtc

API = "https://api.hebbianrobotics.com"
ROBOT = "5f568422-444e-4c82-bfcd-238810552b3a"
ARM = "host2-robot2-arm1"
TOP, WRIST = "overhead", "host2_arm20_wrist"
STALE = 0.40


# Keep cloud transport on the installed standalone CLI, separate from the sim SDK.
CLI = Path.home() / ".local/bin/rua"
CLI = str(CLI) if CLI.exists() else "rua"


def login():
    return (
        os.getenv("RUA_API_TOKEN")
        or json.loads(
            subprocess.check_output(
                [
                    CLI,
                    "auth",
                    "token",
                    "--api-url",
                    API,
                ],
                timeout=10,
            )
        )["access_token"]
    )


def room_access(token):
    req = urllib.request.Request(
        f"{API}/v1/robots/{ROBOT}/media/access-token",
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "rua-hackathon-restore/1.0",
            "X-Rua-Client-Version": subprocess.check_output(
                [CLI, "--version"], text=True, timeout=5
            ).split()[1],
        },
    )
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.load(response)


class Feed:
    def __init__(self, name):
        self.image = self.timestamp = None

    def fresh(self):
        return self.timestamp is not None and time.monotonic() - self.timestamp < STALE

    async def consume(self, track):
        stream = rtc.VideoStream(track, capacity=1, format=rtc.VideoBufferType.RGBA)
        last = None
        try:
            async for event in stream:
                if last is not None and event.timestamp_us <= last:
                    continue
                last = event.timestamp_us
                f = event.frame
                rgba = np.frombuffer(f.data, np.uint8).reshape(f.height, f.width, 4)
                self.image = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
                self.timestamp = time.monotonic()
        finally:
            await stream.aclose()


@asynccontextmanager
async def video(token, cameras=(TOP, WRIST)):
    logging.getLogger("livekit").setLevel(logging.ERROR)
    access = room_access(token)
    feeds = {name: Feed(name) for name in cameras}
    rooms, tasks = [], {}
    shared = {a["name"]: a for a in access.get("shared_cameras") or []}

    async def join(grant, names):
        room = rtc.Room()
        rooms.append(room)

        @room.on("track_subscribed")
        def subscribe(track, publication, participant):
            name = participant.identity
            if name in names and track.kind == rtc.TrackKind.KIND_VIDEO:
                if name in tasks:
                    tasks[name].cancel()
                    feeds[name].timestamp = None
                tasks[name] = asyncio.create_task(feeds[name].consume(track))

        await room.connect(grant["server_url"], grant["token"])

    try:
        async with asyncio.timeout(15):
            try:
                async with asyncio.TaskGroup() as group:
                    if names := feeds.keys() - shared.keys():
                        group.create_task(join(access, names))
                    for name in feeds.keys() & shared.keys():
                        group.create_task(join(shared[name], {name}))
            except* rtc.ConnectError:
                raise ConnectionError("Camera room unavailable") from None
            while not all(f.fresh() for f in feeds.values()):
                for task in tasks.values():
                    if task.done():
                        task.result()
                await asyncio.sleep(0.025)
        yield feeds
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        await asyncio.gather(*(room.disconnect() for room in rooms))
