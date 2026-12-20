"""Read the two RUA video tracks continuously. No motion commands."""

import asyncio
import json
import logging
import math
import os
import subprocess
import time
import urllib.request
from collections import deque
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

import cv2
import numpy as np
from livekit import rtc

API = "https://api.hebbianrobotics.com"
ROBOT = "5f568422-444e-4c82-bfcd-238810552b3a"
ARM = "host2-robot2-arm1"
TOP, WRIST = "overhead", "host2_arm20_wrist"
STALE = 0.40


def login():
    # uv's project environment can shadow the standalone CLI.
    cli = Path.home() / ".local/bin/rua"
    return (
        os.getenv("RUA_API_TOKEN")
        or json.loads(
            subprocess.check_output(
                [
                    str(cli) if cli.exists() else "rua",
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
            "User-Agent": "rua-hackathon-wrench/1.0",
            "X-Rua-Client-Version": version("hebbian-rua"),
        },
    )
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.load(response)


def marker(image, name):
    """Find one red logo bordered by the dark handle in the work area."""
    rows, cols = image.shape[:2]
    if name == TOP:
        if rows < cols:
            return None
        x, y, w, h = 350, 490, 300, 260
        scale = cols / 720
    else:
        x, y, w, h = 40, 20, 240, 195
        scale = cols / 320
    x, y, w, h = (round(v * scale) for v in (x, y, w, h))
    patch = image[y : y + h, x : x + w]
    if not patch.size:
        return None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 80, 105), (10, 255, 255)) | cv2.inRange(
        hsv, (170, 80, 105), (179, 255, 255)
    )
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, components, boxes, _ = cv2.connectedComponentsWithStats(red)
    hits = []
    for index, (a, b, width, height, area) in enumerate(boxes[1:], 1):
        size = area / scale**2
        if name == TOP:
            if not 100 <= size <= 1000:
                continue
            # A diagonal rectangular badge has a nearly square bounding box.
            # Fit only this red component and measure along its own edges.
            component = components[b : b + height, a : a + width] == index
            pixels = cv2.findNonZero(component.astype(np.uint8))
            short, long = sorted(cv2.minAreaRect(pixels)[1])
            if short < 1 or not 1.12 < long / short < 3.5:
                continue
            box_area = (short + 1) * (long + 1)
        elif not (25 <= size <= 6000 and 0.25 < width / height < 4):
            continue
        else:
            box_area = width * height
        if area < box_area * 0.42:
            continue
        pad = max(4, int(max(width, height) * 0.65))
        around = hsv[
            max(0, b - pad) : b + height + pad, max(0, a - pad) : a + width + pad, 2
        ]
        if np.mean(around < 110) > 0.40:
            hits.append((int(x + a + width // 2), int(y + b + height // 2)))
    return hits[0] if len(hits) == 1 else None


class Feed:
    def __init__(self, name):
        self.name = name
        self.image = None
        self.history = deque(maxlen=500)
        self.cost = deque(maxlen=500)

    @property
    def point(self):
        return self.history[-1][1] if self.history else None

    def fresh(self, grace=0.0):
        return bool(
            self.history and time.monotonic() - self.history[-1][0] < STALE + grace
        )

    def stable(self, after=0):
        latest = list(self.history)[-4:]
        return (
            len(latest) == 4
            and self.fresh()
            and latest[0][0] > after
            and latest[-1][0] - latest[0][0] < STALE
            and all(p and math.dist(p, self.point) <= 4 for _, p in reversed(latest))
        )

    async def consume(self, track):
        stream = rtc.VideoStream(track, capacity=1, format=rtc.VideoBufferType.RGBA)
        last = None
        try:
            async for event in stream:
                if last is not None and event.timestamp_us <= last:
                    continue
                last = event.timestamp_us
                start = time.monotonic()
                f = event.frame
                rgba = np.frombuffer(f.data, np.uint8).reshape(f.height, f.width, 4)
                self.image = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
                hit = marker(self.image, self.name)
                self.history.append((start, hit))
                self.cost.append(1000 * (time.monotonic() - start))
        finally:
            await stream.aclose()

    def report(self):
        if len(self.history) < 2:
            return f"{self.name} waiting for video"
        times, hits = zip(*self.history)
        gaps = 1000 * np.diff(times)
        return (
            f"{self.name} • {len(gaps) * 1000 / sum(gaps):.1f} fps • "
            f"p95 gap {np.percentile(gaps, 95):.0f} ms • "
            f"p95 local processing {np.percentile(self.cost, 95):.2f} ms • "
            f"label {sum(p is not None for p in hits)}/{len(hits)} • "
            f"{self.point if self.fresh() else 'STALE'}"
        )


@asynccontextmanager
async def video(token):
    logging.getLogger("livekit").setLevel(logging.ERROR)
    access = room_access(token)
    feeds = {name: Feed(name) for name in (TOP, WRIST)}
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
                    feeds[name].history.clear()
                    feeds[name].cost.clear()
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
