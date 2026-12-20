"""Local simulator controls. Only the physics thread may touch MuJoCo data."""

import json
import math
import socket
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue

import laptop_camera
import numpy as np
from camera_watch import CameraWatch, sample
from mujoco_runtime import mujoco as mj
from overhead import Overhead
from pick import SETUP, Picker
from vision import Vision, request

HERE = Path(__file__).resolve().parent
HOME = SETUP["poses"]
DELAY = 60
# Serve only known browser files. Never expose the checkout as a file server.
HAND_FILES = {
    "/gesture.mjs": (HERE / "gesture.mjs", "text/javascript"),
    "/webcam.mjs": (HERE / "webcam.mjs", "text/javascript"),
    "/hand/vision_bundle.mjs": (HERE / ".hand/vision_bundle.mjs", "text/javascript"),
    "/hand/hand_landmarker.task": (
        HERE / ".hand/hand_landmarker.task",
        "application/octet-stream",
    ),
}
for variant in ("vision_wasm_internal", "vision_wasm_module_internal"):
    for suffix, mime in (("js", "text/javascript"), ("wasm", "application/wasm")):
        asset = f"wasm/{variant}.{suffix}"
        HAND_FILES[f"/hand/{asset}"] = (HERE / ".hand" / asset, mime)


def changed(name, pose, anchor, distance, angle):
    if np.linalg.norm(pose[:3] - anchor[:3]) > distance:
        return True

    # Absolute dot product accounts for the two quaternion signs. A rectangular
    # box also looks the same after a half turn, and tape yaw is immaterial.
    def up(q):
        v = np.zeros(3)
        mj.mju_rotVecQuat(v, np.array([0.0, 0.0, 1.0]), q)
        return v

    a, b = pose[3:], anchor[3:]
    if name == "tape_roll":
        return abs(up(a) @ up(b)) < math.cos(angle)
    match = abs(a @ b)
    if name.endswith("box"):
        rotated = np.zeros(4)
        mj.mju_mulQuat(rotated, b, np.array([0.0, 0.0, 0.0, 1.0]))
        match = max(match, abs(a @ rotated))
    return match < math.cos(angle / 2)


class Monitor:
    def __init__(self, model, data, picker, vision=None, camera=None):
        self.camera = camera
        self.vision = vision
        self.picker = picker
        self.errors = {}
        self.model, self.data = model, data
        self.probe = mj.MjData(model)
        self.pending = Queue(maxsize=10)
        self.state = {}
        self.timers = {}
        self.put_back = False
        self.home = {}
        for name, mm in HOME.items():
            self.home[name] = np.r_[np.array(mm) / 1000, 1.0, 0.0, 0.0, 0.0]
            if not np.allclose(self.pose(data, name), self.home[name]):
                raise ValueError(f"{name} differs from poses/sim-workspace.json")

    def pose(self, data, name):
        start = self.model.body(name).jntadr[0]
        return data.joint(int(start)).qpos

    def blockers(self, name, target):
        # Probe a copy before changing the real scene. Never put an object
        # inside another object or the arm. Contact with the floor is expected.
        self.probe.qpos[:] = self.data.qpos
        self.pose(self.probe, name)[:] = target
        mj.mj_forward(self.model, self.probe)
        body = self.model.body(name)
        blockers = set()
        for contact in self.probe.contact:
            a, b = self.model.geom_bodyid[contact.geom]
            if body.id in (a, b) and a and b:
                other = self.model.body(int(b if a == body.id else a)).name
                blockers.add(other if other in HOME else "arm")
        return blockers

    @property
    def camera_mode(self):
        return self.camera is not None and self.vision.enabled

    def place(self, name, target):
        self.pose(self.data, name)[:] = target
        self.data.joint(int(self.model.body(name).jntadr[0])).qvel[:] = 0
        if not self.camera_mode:
            self.timers.pop(name, None)

    def move(self, cmd):
        if (
            self.vision
            and self.vision.overhead
            and self.picker.holding
            and not self.picker.external
        ):
            if cmd.get("vision") == "auto" and self.vision.paused:
                self.vision.command("auto")
                return
            if cmd.get("vision") == "put_back":
                self.vision.invalidate()
                self.vision.pause("Putting object back at pickup point.")
                self.put_back = True
                self.picker.proceed(put_back=True)
                return
        if self.picker.name or self.picker.external:
            raise ValueError("Wait for the arm to finish")
        if "vision" in cmd:
            previous = self.camera_mode
            self.vision.command(cmd["vision"])
            if previous != self.camera_mode:
                self.timers.clear()
                self.camera.reset()
            return
        name = cmd["name"]
        target = self.home[name].copy()
        if cmd.get("home") is True:
            if "gesture" in cmd:
                current = [
                    round(float(x) * 1000) for x in self.pose(self.data, name)[:2]
                ]
                if (
                    name not in self.timers
                    or cmd["gesture"] != current
                    or (self.vision and (self.vision.paused or self.vision.pending))
                ):
                    raise ValueError("Target changed or unavailable. Try again.")
            if self.camera_mode and (name not in self.timers or self.vision.pending):
                raise ValueError(
                    "Wait for camera identification before requesting a pick."
                )
            if self.vision:
                self.vision.invalidate()
            self.errors.pop(name, None)
            self.timers[name] = (
                None if self.camera_mode else self.pose(self.data, name).copy(),
                0,
            )
            return
        if cmd.get("sample") is True:
            x, y = SETUP["samples"][name]
        else:
            x, y = cmd["x"], cmd["y"]
        if not (60 <= x <= 360 and -200 <= y <= 200):
            raise ValueError("Outside the workspace")
        target[:2] = np.array([x, y]) / 1000
        if self.blockers(name, target):
            raise ValueError("That spot is occupied. Move the other object first.")
        self.errors.pop(name, None)
        self.place(name, target)
        if self.camera_mode:
            self.camera.resample()
        if self.vision:
            self.vision.invalidate()

    def complete(self):
        name = self.picker.name
        destination = self.picker.destination
        error = self.picker.finish()
        pose = self.pose(self.data, name)
        if self.put_back:
            self.put_back = False
            self.vision.pause("Transfer cancelled. Check the scene before resuming.")
            if self.camera:
                self.camera.resample()
            return
        if error or changed(name, pose, destination, 0.005, math.radians(5)):
            self.errors[name] = error or "Placement missed"
        elif not np.array_equal(destination, self.home[name]):
            # An object staged during a swap remains due.
            self.timers[name] = (pose.copy(), 0)
        else:
            self.timers.pop(name, None)

        if self.camera_mode:
            self.camera.resample()
        if self.vision and self.vision.enabled:
            if name in self.errors:
                self.vision.pause(
                    "Physics check failed. Review placement before resuming."
                )
            else:
                self.vision.verify = (
                    name,
                    "displaced" if name in self.timers else "home",
                )

    def dispatch(self, waiting, now):
        due = {
            n
            for n, (_, deadline) in self.timers.items()
            if deadline <= now and n not in self.errors
        }
        ready = [n for n in self.timers if n in due and not waiting[n]]
        staging = not ready
        if staging:
            # A closed cycle requires one lift to a vacant intermediate pose.
            while outside := {n for n in due if waiting[n] - due}:
                due -= outside
            ready = sorted(due)
        if self.vision:
            selected = self.vision.poll(ready, staging, waiting)
            if self.vision.enabled:
                if not selected:
                    return
                ready = [selected]
        if not ready:
            return
        name = ready[0]
        target = self.home[name]
        if staging:
            target = self.home[name].copy()
            for xy in SETUP["buffers"]:
                target[:2] = np.array(xy) / 1000
                if not self.blockers(name, target) and all(
                    np.linalg.norm(target[:2] - h[:2]) > 0.095
                    for h in self.home.values()
                ):
                    break
            else:
                self.errors[name] = "No free buffer"
                return
        try:
            if self.vision and self.vision.enabled and self.vision.overhead:
                if self.vision.source is None:
                    raise ValueError("No overhead pickup point")
                self.picker.plan(
                    name, self.vision.source[1], target, wait_for_place=True
                )
            else:
                self.picker.plan(name, self.pose(self.data, name), target)
        except ValueError as exc:
            self.errors[name] = str(exc)
            if self.vision and self.vision.enabled:
                self.vision.pause(
                    "Motion plan rejected. Reposition the object before resuming."
                )

    def local_timers(self, now):
        for name, home in self.home.items():
            if name == self.picker.name:
                continue
            pose = self.pose(self.data, name)
            if not changed(name, pose, home, 0.005, math.radians(5)):
                if name in self.timers and self.vision and self.vision.pending:
                    self.vision.invalidate()
                self.timers.pop(name, None)
                self.errors.pop(name, None)
            else:
                timer = self.timers.get(name)
                if not timer or changed(name, pose, timer[0], 0.002, math.radians(2)):
                    if self.vision and self.vision.pending:
                        self.vision.invalidate()
                    self.timers[name] = (pose.copy(), now + DELAY)

    def schedule(self, now):
        if self.vision and self.vision.overhead and self.picker.holding:
            name = self.picker.name
            self.picker.phase = "Awaiting placement"
            if self.picker.external:
                self.vision.invalidate()
                self.vision.pause("RUA took control.")
            elif self.pose(self.data, name)[2] < 0.035:
                self.vision.invalidate()
                self.vision.pause("Lift failed or object dropped. Returning gripper.")
                self.put_back = True
                self.picker.proceed(put_back=True)
            elif not self.vision.paused:
                dest = self.picker.destination
                if self.blockers(name, dest):
                    self.vision.invalidate()
                    self.vision.pause("Destination obstructed. Check the scene.")
                elif self.vision.transfer(
                    name, not np.array_equal(dest, self.home[name])
                ):
                    self.picker.proceed()
            return {}
        if self.picker.name and not self.picker.path:
            self.complete()
        idle = not self.picker.name and not self.picker.external
        if self.camera_mode:
            if self.picker.external:
                self.camera.resample()
            ready = idle and self.camera.ready(now, self.vision, self.timers, DELAY)
        else:
            self.local_timers(now)
            ready = idle

        # Recompute from actual footprints so moving a blocker elsewhere
        # releases its dependents without restarting their clocks.
        waiting = {
            n: self.blockers(n, self.home[n])
            for n in self.timers
            if n != self.picker.name
        }
        if self.picker.external and self.vision and self.vision.pending:
            self.vision.invalidate()
        if ready:
            self.dispatch(waiting, now)
        return waiting

    def tick(self, now):
        try:
            cmd, result = self.pending.get_nowait()
        except Empty:
            pass
        else:
            if result.set_running_or_notify_cancel():
                try:
                    self.move(cmd)
                    result.set_result(None)
                except (KeyError, TypeError, ValueError) as exc:
                    result.set_result(str(exc))

        waiting = self.schedule(now)
        state = {}
        for name in HOME:
            pose = self.pose(self.data, name)
            timer = self.timers.get(name)
            left = max(0, math.ceil(round(timer[1] - now, 6))) if timer else None
            state[name] = {
                "x": round(pose[0] * 1000),
                "y": round(pose[1] * 1000),
                "home": HOME[name][:2],
                "seconds": left,
                "phase": self.picker.phase if name == self.picker.name else None,
                "error": self.errors.get(name),
                "external": self.picker.external,
                "height": round(pose[2] * 1000),
                "waiting_for": sorted(waiting.get(name, ())),
            }
        self.state = state
        if self.vision:
            self.vision_state = self.vision.status()
            if self.camera_mode:
                self.vision_state.update(
                    camera=self.camera.status,
                    frames=self.camera.count,
                    holding=getattr(self.picker, "holding", False),
                    overhead=self.vision.view is not None,
                )


def frame(path):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(6)
        sock.connect(str(path))
        sock.sendall(b'{"camera":"overview"}\n')
        with sock.makefile("rb") as stream:
            header = json.loads(stream.readline())
            if "bytes" not in header:
                raise OSError("Camera unavailable")
            return stream.read(header["bytes"])


@contextmanager
def dashboard(monitor, camera_socket):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, mime="application/json", code=200):
            self.send_response(code)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self.reply(
                    (HERE / "desk.html").read_bytes(), "text/html; charset=utf-8"
                )
            elif path in HAND_FILES:
                file, mime = HAND_FILES[path]
                if not file.is_file():
                    return self.send_error(404)
                self.reply(file.read_bytes(), mime)
            elif path == "/reference.jpg":
                self.reply((HERE / "reference.jpg").read_bytes(), "image/jpeg")
            elif path == "/pickup.jpg":
                view = monitor.vision.view
                if not view:
                    return self.send_error(404)
                self.reply(view.jpeg, "image/jpeg")
            elif path == "/live.jpg":
                try:
                    self.reply(frame(camera_socket), "image/jpeg")
                except OSError:
                    self.send_error(503)
            elif path == "/vision":
                self.reply(json.dumps(monitor.vision_state).encode())
            elif path == "/laptop-camera":
                self.reply(
                    json.dumps({"available": laptop_camera.available()}).encode()
                )
            elif path == "/state":
                self.reply(json.dumps(monitor.state).encode())
            else:
                self.send_error(404)

        def do_POST(self):
            if (
                self.path not in ("/move", "/vision", "/laptop-camera")
                or self.headers.get("Host") != "127.0.0.1:8793"
                or self.headers.get("Origin") not in (None, "http://127.0.0.1:8793")
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 512:
                    raise ValueError
                cmd = json.loads(self.rfile.read(size))
                if not isinstance(cmd, dict):
                    raise TypeError
                if self.path == "/laptop-camera":
                    if self.headers.get("Origin") != "http://127.0.0.1:8793" or cmd != {
                        "action": "preview"
                    }:
                        return self.send_error(403)
                    return laptop_camera.preview(self)
                if self.path == "/vision":
                    if self.headers.get("Origin") != "http://127.0.0.1:8793" or cmd.get(
                        "vision"
                    ) not in ("local", "auto", "inspect", "put_back"):
                        raise ValueError
                    cmd = {"vision": cmd["vision"]}
                elif "vision" in cmd or cmd.get("name") not in HOME:
                    raise ValueError
            except (ValueError, TypeError):
                return self.send_error(400)
            result = Future()
            monitor.pending.put((cmd, result))
            try:
                error = result.result(timeout=3)
            except TimeoutError:
                result.cancel()
                return self.send_error(503)
            self.reply(
                json.dumps({"error": error}).encode(), code=409 if error else 200
            )

    with ThreadingHTTPServer(("127.0.0.1", 8793), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield
        finally:
            server.shutdown()


def with_monitor(serve):
    def wrapped(model, data, arms, socket_directory, *, after_step):
        picker = Picker(model, data)
        camera_socket = socket_directory / "scene.camera.sock"
        pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="desk-vision")

        def capture():
            return frame(camera_socket)

        camera = CameraWatch(
            (HERE / "reference.jpg").read_bytes(), lambda: pool.submit(sample, capture)
        )
        overhead = Overhead(model, data)
        vision = Vision(
            lambda task, jpeg=None: pool.submit(
                request, capture if jpeg is None else lambda: jpeg, task
            ),
            overhead=overhead,
        )
        monitor = Monitor(model, data, picker, vision, camera)
        monitor.vision_state = vision.status()

        def step():
            monitor.tick(time.monotonic())
            after_step()

        with pool, dashboard(monitor, camera_socket):
            if mj.get_mjcb_control() is not None:
                raise RuntimeError("MuJoCo already has a controller")
            mj.set_mjcb_control(picker.control)
            try:
                serve(model, data, arms, socket_directory, after_step=step)
            finally:
                mj.set_mjcb_control(None)
                overhead.close()

    return wrapped
