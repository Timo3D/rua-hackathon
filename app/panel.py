"""Loopback-only dashboard. Only the process launcher can enable real jobs."""

import re
from contextlib import asynccontextmanager

from aiohttp import web

from app.restore import ROOT, jpeg

ADDRESS = "127.0.0.1:8774"
ORIGIN = "http://" + ADDRESS


@web.middleware
async def local(request, handler):
    if request.host != ADDRESS or (
        request.method == "POST" and request.headers.get("Origin") != ORIGIN
    ):
        raise web.HTTPForbidden()
    response = await handler(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@asynccontextmanager
async def dashboard(loop):
    app = web.Application(middlewares=[local], client_max_size=2 * 1024 * 1024)

    async def status(request):
        return web.json_response(
            {
                "message": loop.message,
                "monitor": loop.args.monitor,
                "target": loop.target,
                "tools": list(loop.args.tools),
                "busy": loop.busy,
                "scene": loop.scene,
                "excluded": sorted(loop.excluded),
                "auto": loop.args.auto,
                "fresh": loop.feed.fresh(),
                "priority": loop.priority,
            }
        )

    async def frame(request):
        data = (
            loop.reference
            if request.match_info["which"] == "reference"
            else loop.feed.image
        )
        if data is None:
            raise web.HTTPNotFound()
        return web.Response(body=jpeg(data), content_type="image/jpeg")

    def select(action, name):
        if action == "pause":
            loop.paused = True
            return "Pause requested. Check the arm."
        if (
            loop.busy
            or name not in loop.args.tools
            or action not in ("keep", "restore", "allow")
        ):
            raise web.HTTPConflict()
        loop.priority = None
        if action == "keep":
            loop.excluded.add(name)
            return f"Leaving the {name} in place."
        loop.excluded.discard(name)
        if action == "restore":
            loop.priority = name
            return f"Checking the {name}."
        return f"The {name} is eligible for cleanup."

    async def command(request):
        data = await request.json()
        return web.json_response(
            {"reply": select(data.get("action"), data.get("name"))}
        )

    async def voice(request):
        if loop.args.monitor or loop.busy:
            raise web.HTTPConflict()
        clip = await request.read()
        text = await loop.client.audio.transcriptions.create(
            model="gpt-4o-mini-transcribe",
            file=("command.webm", clip, "audio/webm"),
            language="en",
        )
        words = re.sub(r"[^a-z ]", "", text.text.lower()).strip()
        match = re.fullmatch(
            r"(keep|leave|restore|return|allow) (?:the |my )?(light|screwdriver|tape)(?: here)?",
            words,
        )
        reply = "Say keep, restore or allow followed by the tool name."
        if match:
            action, name = match.groups()
            reply = select(
                {"return": "restore", "leave": "keep"}.get(action, action), name
            )
        return web.json_response({"reply": reply})

    async def speech(request):
        # Fixed status vocabulary. The browser cannot submit arbitrary speech text.
        if loop.args.monitor:
            raise web.HTTPForbidden()
        name = loop.priority
        text = f"Checking the {name}." if name else loop.message
        sound = await loop.client.audio.speech.create(
            model="gpt-4o-mini-tts", voice="alloy", input=text
        )
        return web.Response(body=sound.content, content_type="audio/mpeg")

    async def index(request):
        return web.FileResponse(ROOT / "app/panel.html")

    async def gesture(request):
        return web.FileResponse(
            ROOT / "sim/gesture.mjs", headers={"Content-Type": "text/javascript"}
        )

    app.router.add_get("/", index)
    app.router.add_get("/gesture.mjs", gesture)
    app.router.add_get("/status", status)
    app.router.add_get("/image/{which:reference|live}", frame)
    app.router.add_post("/command", command)
    app.router.add_post("/voice", voice)
    app.router.add_post("/speech", speech)
    assets = ROOT / "sim/.hand"
    if assets.is_dir():
        app.router.add_static("/hand", assets)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 8774).start()
        print("Dashboard", ORIGIN, flush=True)
        yield
    finally:
        await runner.cleanup()
