#!/usr/bin/env python3
"""Workbench tidy agent: an OpenAI model plans the arm's moves through function calls.

What the model does: it reads the bench state, decides which tool to move, where and in what
order, and calls pick_up / put_down / go_home. Nothing moves unless the model calls a function.
What is taught by hand: where each tool sits. Every tool has a bench spot and a storage place,
recorded with scripts/record-poses.sh. The functions replay those positions with scripts/goto.sh,
and reject steps that make no sense (for example picking up while already holding something).

Triggers: a double tap on a tool (hand tracking in the browser page, or a double-click),
a tool left untouched on the bench for --idle seconds, or a typed instruction.

Run it:  python3 app/tidy/tidy.py            plans only, the arm does not move
         python3 app/tidy/tidy.py --live     the driver runs this: the arm moves
Then open http://127.0.0.1:8794/
"""
import argparse, json, math, os, signal, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:   # only the camera-found pick needs these
    import numpy as np
    from kinematics import Arm
except ImportError:
    np = Arm = None

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
# The fastest pairing we measured on the day. OPENAI_MODEL=gpt-6.3-astra OPENAI_SERVICE_TIER= also works, more slowly.
MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-astra")
TIER = os.environ.get("OPENAI_SERVICE_TIER", "ultrafast" if MODEL == "gpt-6-astra" else "")
# The tools on the bench, and how wide the jaws open before coming down over each one.
CATALOGUE = {
    "screwdriver": {"label": "Screwdriver", "jaws_percent": 50},
    "light": {"label": "Fill light", "jaws_percent": 70},
    "tape": {"label": "Tape roll", "jaws_percent": 50},
}

INSTRUCTIONS = """You plan the movements of an SO-101 robot arm that keeps an engineer's workbench tidy.

Each tool has two taught locations: "bench", where the engineer works with it, and "place", its
storage spot. You decide what to move, where, and in what order, and you call the functions to do
it. A safety layer rejects impossible steps and tells you why.

- The gripper holds one tool at a time: pick_up, then put_down, before touching the next tool.
- Double tap: the engineer is done with that tool. Return it to its place now.
- Idle check: return every tool on the bench that has gone untouched for at least the idle
  threshold. Leave recently touched tools where they are: the engineer is using them.
- Follow a typed instruction from the operator when one is given.
- Camera: when a picture of the bench is attached, find each tool you are about to pick up from the
  bench in that picture and pass the point where the gripper should close on it as seen_x and seen_y:
  the middle of the fill light, the middle of the screwdriver's handle, or the point on the tape
  roll's wall nearest the arm's base. If you cannot clearly see the tool, do not pick it up; say so.
  A tool in its storage place is always picked up from its recorded spot: pass null for both.
  With no picture attached, pass null for both.
- The bench state comes with every request. Call get_bench_state only if you need a fresh one.
- Plan the whole sequence first, then issue all of its function calls in one turn, in order. They
  run one after another, and if one fails the rest are cancelled.
- If a step fails, do not repeat it more than once. Stop and report.
- When nothing is left to move, call go_home, then reply with one short sentence saying what you
  did and why."""

TOOL_SPECS = [
    {"type": "function", "name": "get_bench_state", "strict": True,
     "description": "Where every tool is, how long since a hand touched it, and what the gripper holds.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"type": "function", "name": "pick_up", "strict": True,
     "description": "Move above the tool, open the jaws, lower, grip it and lift it clear. With seen_x and seen_y the arm goes to "
                    "where you see the tool in the attached picture; with null for both it goes to the tool's recorded spot.",
     "parameters": {"type": "object", "properties": {
         "tool": {"type": "string", "enum": list(CATALOGUE)},
         "seen_x": {"type": ["number", "null"], "description": "Picture x of the grip point, 0 at the left edge to 1000 at the right edge"},
         "seen_y": {"type": ["number", "null"], "description": "Picture y of the grip point, 0 at the top edge to 1000 at the bottom edge"}},
                    "required": ["tool", "seen_x", "seen_y"], "additionalProperties": False}},
    {"type": "function", "name": "put_down", "strict": True,
     "description": "Carry the held tool to one of its two locations, lower it, let go and rise clear.",
     "parameters": {"type": "object", "properties": {"tool": {"type": "string", "enum": list(CATALOGUE)},
                                                     "destination": {"type": "string", "enum": ["place", "bench"]}},
                    "required": ["tool", "destination"], "additionalProperties": False}},
    {"type": "function", "name": "go_home", "strict": True,
     "description": "Move the empty arm to its home pose, clear of the bench.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
]


def api_key():
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    for path in (REPO / ".env", REPO.parent / "secrets" / "openai_api"):
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith("OPENAI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'") or None
            if line and "=" not in line and not line.startswith("#") and path.name != ".env":
                return line
    return None


class Bench:
    """What the program believes about the bench. The camera page and the operator keep it honest."""

    shift = (0.0, 0.0)   # millimetres added to every camera-found spot, set with --shift

    def __init__(self, live, speed, idle, auto):
        self.live, self.speed, self.idle, self.auto = live, speed, idle, auto
        now = time.time()
        self.tools = {name: {"location": "bench", "touched": now} for name in CATALOGUE}
        self.holding = None
        self.parked = False          # True once the arm is known to be above the bench or at home
        self.busy = False
        self.fault = None
        self.log = []
        self.lock = threading.Lock()
        self.process = None
        self.positions = json.loads((REPO / "poses/positions.json").read_text())
        # Camera-found picks: the page sends pictures and the operator's marks; see seen_spot().
        self.camera_on, self.frame, self.frame_at, self.pairs, self.seen = False, None, 0.0, {}, None
        urdf = Path(os.environ.get("SO101_URDF") or REPO.parent / "rua/robots/so101/robot-soft-gripper-camera.urdf")
        self.arm = Arm(urdf) if Arm and urdf.is_file() else None

    def say(self, kind, text):
        entry = {"at": time.strftime("%H:%M:%S"), "kind": kind, "text": text}
        self.log.append(entry)
        del self.log[:-200]
        print(f"{entry['at']}  {kind:8s} {text}", flush=True)

    def state(self):
        now = time.time()
        return {"holding": self.holding, "idle_threshold_seconds": self.idle,
                "tools": {n: {"label": CATALOGUE[n]["label"], "location": t["location"],
                              "seconds_since_touched": round(now - t["touched"])} for n, t in self.tools.items()}}

    # --- the taught positions behind each location -------------------------------------------
    def spots(self, tool, location):
        """(above, grip, release) position names for a tool at its bench spot or its storage place."""
        has = self.positions.__contains__
        if location == "bench":
            return f"{tool}-up", f"{tool}-grip" if has(f"{tool}-grip") else tool, f"{tool}-place"
        if has(f"{tool}-drop"):
            return f"{tool}-drop-up", f"{tool}-drop-grip" if has(f"{tool}-drop-grip") else f"{tool}-drop", f"{tool}-drop-place"
        return f"corner-{tool}-up", f"corner-{tool}", f"corner-{tool}-place"

    # --- finding a tool with the camera ---------------------------------------------------------
    def picture_to_table(self):
        """The map from picture points (0 to 1) to table mm, fitted to the operator's marks. A mark is a
        click on a tool while it sat on a recorded spot. Needs three or more that are not in a line."""
        marks = list(self.pairs.values())
        if not np or len(marks) < 3:
            return None
        picture = np.array([[u, v, 1.0] for u, v, _, _ in marks])
        fit, _, rank, _ = np.linalg.lstsq(picture, np.array([[x, y] for _, _, x, y in marks]), rcond=None)
        spread = np.linalg.svd(picture[:, :2] - picture[:, :2].mean(0), compute_uv=False)[-1]
        return fit if rank == 3 and spread > 0.03 else None

    def camera_problem(self):
        """Why the planner cannot use the camera right now, or None if it can."""
        if not self.camera_on:
            return "finding tools with the camera is switched off"
        if not self.arm:
            return "numpy or the arm's URDF is missing on this computer"
        if self.picture_to_table() is None:
            return f"the camera is not calibrated: mark three tools on their recorded spots (marked so far: {len(self.pairs)})"
        if time.time() - self.frame_at > 6:
            return "the page has not sent a fresh picture"
        return None

    def seen_spot(self, tool, u, v):
        """Positions for picking a tool up where the camera sees it: (above, grip, positions file), or the reason not."""
        x, y = (np.array([u, v, 1.0]) @ self.picture_to_table() + np.array(self.shift)).tolist()
        bench, place, above = self.positions[self.spots(tool, "bench")[1]], self.positions[self.spots(tool, "place")[1]], self.positions[f"{tool}-up"]
        b, d = np.array(bench["tool_position_mm"]), np.array(place["tool_position_mm"])
        # Height: start from the height this tool is gripped at in its storage place, then follow the
        # slope its two recorded spots show. The arm's own height reading is not level across the table.
        along = float(np.clip(np.dot(np.array([x, y]) - d[:2], b[:2] - d[:2]) / np.dot(b[:2] - d[:2], b[:2] - d[:2]), 0, 1.15))
        z = float(d[2] + along * (b[2] - d[2]))
        lean_place, lean_bench = self.arm.tilt(place["joints_degrees"]), self.arm.tilt(bench["joints_degrees"])
        self.seen = {"tool": tool, "u": u, "v": v, "x": round(x), "y": round(y), "at": time.strftime("%H:%M:%S")}
        where = f"the camera puts the {tool} at table x {x:.0f}, y {y:.0f} mm" + (f" (after a shift of {self.shift[0]:+.0f}, {self.shift[1]:+.0f} mm)" if any(self.shift) else "")
        if not 100 <= math.hypot(x - self.arm.axis_x, y) <= 330 or x < 20:
            return f"{where}, which the arm cannot reach"
        low = self.arm.reach(x, y, z, lean_place + along * (lean_bench - lean_place), bench["joints_degrees"])
        high = None if low is None else self.arm.reach(x, y, z + 70, self.arm.tilt(low), low)
        if high is None:
            return f"{where}, which the arm cannot reach with the gripper pointing down"

        def position(q, like):   # the same allowance for sag as the recorded position it resembles
            sag = np.array(like["setpoint_degrees"]) - np.array(like["joints_degrees"])
            sag[[0, 4]] = 0
            return {"arm": like["arm"], "joints_degrees": [round(float(a), 3) for a in q], "setpoint_degrees": [round(float(a), 3) for a in q + sag],
                    "tool_position_mm": [round(float(a), 1) for a in self.arm.pose(q)[0]]}

        handle, path = tempfile.mkstemp(prefix="tidy-positions-", suffix=".json")
        with os.fdopen(handle, "w") as file:
            json.dump({**self.positions, "seen-grip": position(low, bench), "seen-up": position(high, above)}, file)
        self.say("camera", f"{where}, {math.hypot(x - b[0], y - b[1]):.0f} mm from its recorded bench spot. Grip height {z:.0f} mm.")
        return "seen-up", "seen-grip", path

    def replay(self, steps, positions=None):
        """Replay positions with scripts/goto.sh. Returns (ok, last lines of its output)."""
        command = [str(REPO / "scripts/goto.sh"), "--speed", str(self.speed)] + ([] if self.live else ["--dry-run"]) + steps
        self.process = subprocess.Popen(command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                        env={**os.environ, **({"POSITIONS_FILE": positions} if positions else {})})
        try:
            out, _ = self.process.communicate(timeout=240)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGINT)
            out = "timed out after 240 s"
        ok = self.process.returncode == 0
        self.process = None
        lines = [l for l in out.strip().splitlines() if l.strip()]
        return ok, " | ".join(lines[-2:])[-300:] if self.live or not ok else f"dry run: {len(steps)} steps planned, nothing sent"

    # --- the functions the model can call ------------------------------------------------------
    def pick_up(self, tool, seen_x=None, seen_y=None):
        t = self.tools[tool]
        if self.holding:
            return f"REJECTED: the gripper already holds the {self.holding}. Put it down first."
        above, grip, _ = self.spots(tool, t["location"])
        positions = None
        if seen_x is not None and seen_y is not None:
            if t["location"] != "bench":
                return "REJECTED: a tool in its storage place is picked up from its recorded spot. Pass null for seen_x and seen_y."
            if self.camera_problem():
                return f"REJECTED: camera coordinates cannot be used: {self.camera_problem()}. Pass null to use the recorded spot."
            if not (0 <= seen_x <= 1000 and 0 <= seen_y <= 1000):
                return "REJECTED: seen_x and seen_y must be between 0 and 1000."
            found = self.seen_spot(tool, seen_x / 1000, seen_y / 1000)
            if isinstance(found, str):
                return f"REJECTED: {found}. Nothing moved."
            above, grip, positions = found
        steps = ([] if self.parked else ["home"]) + [above, f"jaws:{CATALOGUE[tool]['jaws_percent']}", grip, "close", above]
        try:
            ok, detail = self.replay(steps, positions)
        finally:
            if positions:
                os.unlink(positions)
        if not ok:
            return self.failed(f"pick_up({tool})", detail)
        self.parked, self.holding = True, tool
        t["came_from"], t["location"] = t["location"], "held"
        return f"OK: holding the {tool}, lifted clear of its {t['came_from']} spot. {detail}"

    def put_down(self, tool, destination):
        if self.holding != tool:
            return f"REJECTED: the gripper is not holding the {tool} (holding: {self.holding}). pick_up first."
        above, _, release = self.spots(tool, destination)
        via = self.positions.get(above, {}).get("carry_via")
        ok, detail = self.replay(([via] if via else []) + [above, release, f"jaws:{CATALOGUE[tool]['jaws_percent']}", above])
        if not ok:
            return self.failed(f"put_down({tool}, {destination})", detail)
        self.holding = None
        self.tools[tool].update(location=destination, touched=time.time())
        return f"OK: the {tool} is at its {destination} spot and the gripper is empty. {detail}"

    def go_home(self):
        if self.holding:
            return f"REJECTED: still holding the {self.holding}. Put it down before going home."
        ok, detail = self.replay(["home"])
        if not ok:
            return self.failed("go_home", detail)
        self.parked = True
        return f"OK: at home. {detail}"

    def failed(self, what, detail):
        self.fault = f"{what} did not complete: {detail}"
        return f"FAILED: {detail}. The arm is holding where it stopped. Do not continue; report this."

    def dispatch(self, name, args):
        if name == "get_bench_state":
            return json.dumps(self.state())
        if name == "pick_up" and args.get("tool") in CATALOGUE:
            return self.pick_up(args["tool"], args.get("seen_x"), args.get("seen_y"))
        if name == "put_down" and args.get("tool") in CATALOGUE and args.get("destination") in ("place", "bench"):
            return self.put_down(args["tool"], args["destination"])
        if name == "go_home":
            return self.go_home()
        return f"REJECTED: unknown function or arguments: {name}({args})"


def ask_openai(key, body):
    request = urllib.request.Request("https://api.openai.com/v1/responses", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"OpenAI returned HTTP {error.code}: {error.read().decode(errors='replace')[:300]}") from None


def plan_and_act(bench, key, event):
    """One agent run: hand the event to the model and carry out its function calls until it stops."""
    base = {"model": MODEL, "instructions": INSTRUCTIONS, "tools": TOOL_SPECS, "parallel_tool_calls": True,
            "reasoning": {"effort": "low"}}
    if TIER:
        base["service_tier"] = TIER
    text = f"{event}\n\nBench state: {json.dumps(bench.state())}"
    content = [{"type": "input_text", "text": text}]
    if bench.camera_problem() is None:
        fit = bench.picture_to_table()
        base_at = np.linalg.solve(fit[:2].T, np.array([bench.arm.axis_x, 0.0]) - fit[2]) * 1000
        content[0]["text"] += (f"\n\nA picture of the bench, taken a moment ago, is attached. Picture coordinates run 0 to 1000 across and 0 to 1000 down. "
                               f"The arm's base is at picture point ({base_at[0]:.0f}, {base_at[1]:.0f}), which may be outside the picture.")
        content.append({"type": "input_image", "image_url": bench.frame})
        bench.say("camera", "one picture of the bench goes to the planner with this request")
    elif bench.camera_on:
        content[0]["text"] += f"\n\nNo picture is attached: {bench.camera_problem()}."
    body = {**base, "input": [{"role": "user", "content": content}]}
    started = time.time()
    for _ in range(14):
        reply = ask_openai(key, body)
        calls = []
        for item in reply.get("output", []):
            if item.get("type") == "function_call":
                calls.append(item)
            elif item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "output_text" and part.get("text", "").strip():
                        bench.say("model", part["text"].strip())
        if not calls:
            bench.say("done", f"{reply.get('model', MODEL)} finished in {time.time() - started:.0f} s")
            return
        outputs = []
        for call in calls:
            args = json.loads(call.get("arguments") or "{}")
            bench.say("plan", f"{call['name']}({', '.join(f'{k}={v}' for k, v in args.items())})")
            result = bench.dispatch(call["name"], args) if not bench.fault else f"REJECTED: stopped after a fault: {bench.fault}"
            bench.say("result", result)
            outputs.append({"type": "function_call_output", "call_id": call["call_id"], "output": result})
        body = {**base, "previous_response_id": reply["id"], "input": outputs}
    bench.say("error", "the model did not finish within 14 rounds")


def trigger(bench, key, event):
    """Start one agent run in the background unless one is already going."""
    with bench.lock:
        refusal = "the arm is already working" if bench.busy else f"stopped ({bench.fault}). Press Resume first" if bench.fault else None
        if refusal:
            bench.say("refused", f"{event[:80]} Not started: {refusal}.")
            return refusal
        bench.busy = True

    def work():
        try:
            bench.say("event", event)
            plan_and_act(bench, key, event)
        except Exception as error:  # an API or network failure stops the run; the arm stays where it is
            bench.fault = str(error)
            bench.say("error", str(error))
        finally:
            bench.busy = False

    threading.Thread(target=work, daemon=True).start()
    return "started"


def idle_watch(bench, key):
    while True:
        time.sleep(1)
        if not bench.auto or bench.busy or bench.fault:
            continue
        now = time.time()
        stale = [n for n, t in bench.tools.items() if t["location"] == "bench" and now - t["touched"] >= bench.idle]
        if stale:
            trigger(bench, key, f"Idle check: no hand has touched these tools on the bench for at least {bench.idle} s: {', '.join(stale)}.")


def serve(bench, key, port):
    files = {"/": (HERE / "index.html", "text/html"), "/gesture.mjs": (REPO / "sim/gesture.mjs", "text/javascript")}
    kinds = {".mjs": "text/javascript", ".js": "text/javascript", ".wasm": "application/wasm", ".task": "application/octet-stream"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/state":
                return self.send(200, {**bench.state(), "busy": bench.busy, "fault": bench.fault, "live": bench.live,
                                       "auto": bench.auto, "model": MODEL, "log": bench.log[-60:],
                                       "camera": {"on": bench.camera_on, "problem": bench.camera_problem(), "marks": len(bench.pairs), "seen": bench.seen}})
            if path in files:
                return self.send(200, files[path][0].read_bytes(), files[path][1])
            if path.startswith("/hand/"):
                asset = (REPO / "sim/.hand" / path[6:]).resolve()
                if asset.is_file() and (REPO / "sim/.hand").resolve() in asset.parents:
                    return self.send(200, asset.read_bytes(), kinds.get(asset.suffix, "application/octet-stream"))
            self.send(404, {"error": "not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self.send(400, {"error": "bad JSON"})
            tool = data.get("tool")
            if self.path == "/frame" and str(data.get("image", "")).startswith("data:image/jpeg;base64,") and len(data["image"]) < 3_000_000:
                bench.frame, bench.frame_at = data["image"], time.time()
                return self.send(200, {"ok": True})
            if self.path == "/camera":
                bench.camera_on = bool(data.get("on"))
                return self.send(200, {"ok": True})
            if self.path == "/mark":   # the operator clicked a tool in the picture while it sat on a recorded spot
                if data.get("clear"):
                    bench.pairs.clear()
                elif tool in CATALOGUE and data.get("location") in ("bench", "place"):
                    spot = bench.positions[bench.spots(tool, data["location"])[1]]["tool_position_mm"]
                    bench.pairs[(tool, data["location"])] = (float(data["u"]), float(data["v"]), spot[0], spot[1])
                return self.send(200, {"marks": len(bench.pairs)})
            if self.path == "/double-tap" and data.get("at") and not tool:
                u, v = (round(float(a) * 1000) for a in data["at"])
                return self.send(200, {"reply": trigger(bench, key, f"Double tap seen by hand tracking at picture point ({u}, {v}). Work out which tool is there from the attached picture; the engineer is done with it.")})
            if self.path == "/touch" and tool in CATALOGUE:
                bench.tools[tool]["touched"] = time.time()
                return self.send(200, {"ok": True})
            if self.path == "/double-tap" and tool in CATALOGUE:
                source = "hand tracking" if data.get("source") == "camera" else "a click on the page"
                where = bench.tools[tool]["location"]
                return self.send(200, {"reply": trigger(bench, key, f"Double tap on the {CATALOGUE[tool]['label']} ({tool}), seen by {source}. It is at its {where} spot.")})
            if self.path == "/instruction" and str(data.get("text", "")).strip():
                return self.send(200, {"reply": trigger(bench, key, f"Typed instruction from the operator: {str(data['text']).strip()[:300]}")})
            if self.path == "/moved" and tool in CATALOGUE and data.get("location") in ("bench", "place") and not bench.busy:
                bench.tools[tool].update(location=data["location"], touched=time.time())
                bench.say("operator", f"says the {tool} is now at its {data['location']} spot")
                return self.send(200, {"ok": True})
            if self.path == "/auto":
                bench.auto = bool(data.get("on"))
                for t in bench.tools.values():
                    t["touched"] = time.time()
                return self.send(200, {"ok": True})
            if self.path == "/stop":
                bench.fault = bench.fault or "stopped by the operator"
                if bench.process:
                    os.killpg(bench.process.pid, signal.SIGINT)
                if bench.live:
                    subprocess.run(["bash", "-c", ". scripts/_rua-env.sh && rua stop"], cwd=REPO, capture_output=True, timeout=20)
                bench.say("operator", "pressed Stop")
                return self.send(200, {"ok": True})
            if self.path == "/resume" and not bench.busy:
                bench.fault, bench.parked = None, False
                if bench.holding:   # after a stop the operator takes the tool out of the jaws and says where it is
                    bench.tools[bench.holding]["location"] = bench.tools[bench.holding].get("came_from", "bench")
                    bench.holding = None
                for t in bench.tools.values():
                    t["touched"] = time.time()
                bench.say("operator", "pressed Resume")
                return self.send(200, {"ok": True})
            self.send(400, {"error": "not accepted"})

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="send the moves to the arm (the driver runs this)")
    parser.add_argument("--speed", type=float, default=12, help="fastest joint speed in degrees per second (default 12)")
    parser.add_argument("--idle", type=int, default=60, help="seconds a tool may sit untouched on the bench before it is put away (default 60)")
    parser.add_argument("--auto", action="store_true", help="start with the idle check on. Otherwise tick the box on the page")
    parser.add_argument("--port", type=int, default=8794)
    parser.add_argument("--shift", metavar="X,Y", default="0,0", help="millimetres added to every spot the camera finds, when the gripper comes down beside the tool: X away from the arm's base, Y to the arm's left (default 0,0)")
    parser.add_argument("--once", metavar="TEXT", help="run one typed instruction in the terminal and exit, without the page")
    args = parser.parse_args()
    key = api_key()
    if not key:
        sys.exit("Stopped: no OpenAI key. Put OPENAI_API_KEY=... in the repo's .env file.")
    bench = Bench(args.live, args.speed, args.idle, args.auto and not args.once)
    try:
        bench.shift = tuple(float(a) for a in args.shift.split(','))
        assert len(bench.shift) == 2 and all(abs(a) <= 60 for a in bench.shift)
    except (ValueError, AssertionError):
        sys.exit('--shift takes two numbers of at most 60 mm, like --shift 15,-10')
    missing = [p for tool in CATALOGUE for place in ("bench", "place") for p in bench.spots(tool, place) if p not in bench.positions]
    if missing or "home" not in bench.positions:
        sys.exit(f"Stopped: positions not recorded yet: {', '.join(missing) or 'home'}. See poses/README.md.")
    bench.say("start", f"model {MODEL}{' on the ' + TIER + ' tier' if TIER else ''}; " + ("LIVE: the arm will move" if args.live else "dry run: plans only, the arm does not move"))
    if args.once:
        bench.busy = True
        bench.say("event", args.once)
        plan_and_act(bench, key, f"Typed instruction from the operator: {args.once}")
        return
    threading.Thread(target=idle_watch, args=(bench, key), daemon=True).start()
    print(f"Open http://127.0.0.1:{args.port}/   (Ctrl+C here to quit)", flush=True)
    try:
        serve(bench, key, args.port)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
