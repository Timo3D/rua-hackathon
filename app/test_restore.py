"""Offline only. Fake camera, Responses API and motion."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from pydantic import ValidationError

from app import restore as r


def scene(**changes):
    return r.Scene(
        **(
            {
                "light": "drop",
                "screwdriver": "home",
                "tape": "home",
                "pick": "light",
                "home_clear": True,
            }
            | changes
        )
    )


class RestoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)
        for name in ("home", "drop"):
            (path / f"{name}.jpg").write_bytes(name.encode())
        self.feeds = {
            n: Mock(image=np.zeros((320, 320, 3), np.uint8)) for n in (r.TOP, r.WRIST)
        }
        with patch.object(r, "OBS", path):
            self.driver = r.Driver(self.feeds, Mock())
        self.driver.confirm = AsyncMock()
        self.driver.execute = AsyncMock()
        self.ask = self.enterContext(patch.object(r, "ask"))
        self.enterContext(patch.object(r.asyncio, "sleep", new_callable=AsyncMock))
        self.enterContext(patch("builtins.print"))

    def test_invalid_choices(self):
        for result in [
            scene(tape="unclear"),
            scene(home_clear=False),
            scene(pick="tape"),
            scene(pick="wait"),
        ]:
            with self.assertRaises(r.Pause):
                result.choose()
        with self.assertRaises(ValidationError):
            scene(x=42)
        with self.assertRaises(r.Pause):
            r.route("wrench")

    async def test_preview_only(self):
        self.ask.return_value = scene()
        with patch.object(r.subprocess, "run") as run:
            await self.driver.run(False, 60)
            self.assertIn("--dry-run", run.call_args.args[0])
        self.driver.confirm.assert_not_awaited()

    async def test_lift_place_verify(self):
        del self.driver.execute
        self.ask.side_effect = [
            scene(),
            scene(),
            r.Held(held="light", action="place_home"),
            scene(light="home", pick="wait", home_clear=False),
        ]
        with patch.object(r, "replay"):
            await self.driver.run(True, 60)
        self.assertEqual(
            [len(call.args[3]) for call in self.ask.call_args_list], [3, 3, 4, 3]
        )
        self.assertEqual(
            [call.args[0] for call in self.driver.confirm.await_args_list],
            ["LIFT light", "PLACE light"],
        )

    async def test_auto_rechecks_and_moves_without_prompts(self):
        del self.driver.execute
        self.ask.side_effect = [
            scene(),
            scene(),
            r.Held(held="light", action="place_home"),
            scene(light="home", pick="wait", home_clear=False),
        ]
        with patch.object(r, "replay") as replay:
            await self.driver.run(False, 0, auto=True)
            self.assertEqual(
                [call.args[0] for call in replay.await_args_list],
                list(r.route("light")),
            )
        self.driver.confirm.assert_not_awaited()

    async def test_auto_does_nothing_when_home(self):
        self.ask.return_value = scene(light="home", pick="wait", home_clear=False)
        await self.driver.run(False, 0, auto=True)
        self.driver.execute.assert_not_awaited()

    async def test_auto_rejects_unknown_or_changed_pickup(self):
        for results in [[scene(light="elsewhere")], [scene(), scene(light="unclear")]]:
            self.ask.side_effect = results
            with self.assertRaises(r.Pause):
                await self.driver.run(False, 0, auto=True)
        self.driver.execute.assert_not_awaited()

    async def test_home_only_never_moves(self):
        self.driver.refs.pop()
        self.ask.return_value = scene()
        await self.driver.run(False, 0, auto=True)
        self.driver.execute.assert_not_awaited()
        self.assertEqual(len(self.ask.call_args.args[3]), 2)

    async def test_changed_during_countdown(self):
        self.ask.side_effect = [scene(), scene(pick="wait")]
        with self.assertRaises(r.Pause):
            await self.driver.run(True, 60)
        self.driver.confirm.assert_not_awaited()

    async def test_wrong_grip(self):
        self.ask.side_effect = [scene(), r.Held(held="tape", action="place_home")]
        with self.assertRaises(r.Pause):
            await self.driver.run(True, 0)
        self.driver.execute.assert_awaited_once()

    async def test_failed_verification_never_retries(self):
        self.ask.side_effect = [
            scene(),
            r.Held(held="light", action="place_home"),
            scene(),
        ]
        with self.assertRaises(r.Pause):
            await self.driver.run(True, 0)
        self.assertEqual(self.driver.execute.await_count, 2)

    async def test_stale_or_changed(self):
        self.feeds[r.WRIST].fresh.return_value = False
        with self.assertRaises(r.Pause):
            await self.driver.run(True, 0)
        self.ask.assert_not_called()
        self.feeds[r.WRIST].fresh.return_value = True
        with self.assertRaises(r.Pause):
            self.driver.check(np.full((320, 320, 3), 255, np.uint8))

    async def test_camera_loss_interrupts_replay(self):
        monitor = Mock(side_effect=[None, r.Pause("stale")])
        with (
            patch.object(r.subprocess, "Popen") as popen,
            patch.object(r.os, "killpg") as kill,
            patch.object(r.subprocess, "run") as stop,
        ):
            popen.return_value.poll.return_value = None
            with self.assertRaises(r.Pause):
                await r.replay(["home"], monitor)
            kill.assert_called_once()
            self.assertEqual(stop.call_args.args[0], [r.CLI, "stop"])

    def test_saved_routes(self):
        for name in r.TOOLS:
            lift, place = r.route(name)
            self.assertEqual(lift[1], name + "-drop-up")
            self.assertEqual(
                lift[3], name + "-drop" + ("" if name == "screwdriver" else "-grip")
            )
            self.assertIn(name + "-place", place)
            self.assertEqual(place[-1], "home")


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_responses_request(self):
        async def denied(request):
            self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
            self.assertIn(b"home_clear", request.content)
            return r.httpx2.Response(401, json={"error": {"message": "offline"}})

        async with r.openai.AsyncOpenAI(
            api_key="offline",
            base_url="https://api.openai.com/v1",
            max_retries=0,
            http_client=r.httpx2.AsyncClient(transport=r.httpx2.MockTransport(denied)),
        ) as client:
            with self.assertRaises(r.openai.AuthenticationError):
                await r.ask(client, r.Scene, r.PROMPT + r.PLAN, [r.image(b"frame")])
