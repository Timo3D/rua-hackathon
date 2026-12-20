"""No network or real key required for the vision tests."""

import json
import unittest
from concurrent.futures import Future
from unittest.mock import patch

import httpx2
import numpy as np
import openai
from monitor import HERE, Monitor, mj
from overhead import View
from test_monitor import InstantPicker
from vision import (
    Assessment,
    PickAction,
    PlaceAction,
    Vision,
    VisionError,
    compare,
    request,
)


def assessment(**overrides):
    defaults = {
        "small_box": "displaced",
        "long_box": "home",
        "tape_roll": "home",
        "t_piece": "home",
        "pick": "small_box",
        "grip": "short_sides",
    }
    return Assessment(**(defaults | overrides))


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def submit(task):
            self.calls.append(task)
            return Future()

        self.vision = Vision(submit)
        model = mj.MjModel.from_xml_path(str(HERE / "objects.xml"))
        self.desk = Monitor(model, mj.MjData(model), InstantPicker(), self.vision)
        self.desk.move({"name": "small_box", "sample": True})
        self.desk.tick(0)

    def due(self):
        self.vision.command("auto")
        self.desk.tick(59)
        self.assertFalse(self.calls)
        self.desk.tick(60)
        self.desk.tick(61)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.desk.picker.name)

    def test_approval_and_verification(self):
        self.due()
        self.vision.pending.set_result(assessment())
        self.desk.tick(62)
        self.assertEqual(self.desk.picker.name, "small_box")
        self.desk.place("small_box", self.desk.home["small_box"])
        self.desk.tick(63)
        self.assertEqual(len(self.calls), 2)
        self.vision.pending.set_result(
            assessment(small_box="home", pick="wait", grip="none")
        )
        self.desk.tick(64)
        self.assertIsNone(self.vision.verify)
        self.assertFalse(self.vision.paused)
        self.assertEqual(len(self.calls), 2)

    def test_wrong_grasp_pauses(self):
        self.due()
        self.vision.pending.set_result(assessment(grip="rim"))
        self.desk.tick(62)
        self.assertTrue(self.vision.paused)
        self.assertIsNone(self.desk.picker.name)

    def test_missing_overhead_marker_never_guesses(self):
        vision = Vision(lambda task: self.fail("No call needed"), lambda: View(b"", {}))
        vision.command("auto")
        self.assertIsNone(vision.poll(["small_box"], False, {}))
        self.assertTrue(vision.paused)
        self.assertIsNone(vision.source)

    def test_mismatched_and_stale_markers_block_pick(self):
        before = View(b"top", {"A": ("small_box", np.array([0.175, 0.17]))})
        moved = View(b"fresh", {"A": ("small_box", np.array([0.17, 0.17]))})
        for marker, after in [("B", before), ("A", moved)]:
            frames = iter([before, after])
            vision = Vision(lambda task: Future(), frames.__next__)
            vision.command("auto")
            vision.poll(["small_box"], False, {})
            vision.pending.set_result(
                PickAction(
                    **assessment().model_dump(), action="pick_and_lift", marker=marker
                )
            )
            self.assertIsNone(vision.poll(["small_box"], False, {}))
            self.assertTrue(vision.paused)
            self.assertIsNone(vision.source)

    def test_place_requires_matching_lift_and_destination(self):
        for held, action in [
            ("small_box", "wait"),
            ("long_box", "place_home"),
            ("small_box", "place_buffer"),
        ]:
            v = Vision(lambda task: Future())
            v.command("auto")
            self.assertFalse(v.transfer("small_box", False))
            v.pending.set_result(PlaceAction(action=action, held=held))
            self.assertFalse(v.transfer("small_box", False))
            self.assertTrue(v.paused)
            self.assertFalse(v.transfer("small_box", False))
            self.assertEqual(v.calls, 1)

    def test_stale_plan(self):
        self.due()
        self.desk.move({"name": "small_box", "x": 180, "y": 150})
        self.vision.pending.set_result(assessment())
        self.desk.tick(62)
        self.assertTrue(self.vision.paused)
        self.assertIsNone(self.desk.picker.name)

    def test_blocked_pick_rejected(self):
        self.desk.move({"name": "long_box", "x": 130, "y": 100})
        self.desk.tick(0)
        self.due()
        self.vision.pending.set_result(assessment())
        self.desk.tick(62)
        self.assertTrue(self.vision.paused)
        self.assertIsNone(self.desk.picker.name)

    def test_failure_private_and_no_automatic_retry(self):
        self.due()
        self.vision.pending.set_exception(RuntimeError("sensitive response"))
        for i in range(62, 90):
            self.desk.tick(i)
        self.assertNotIn("sensitive", json.dumps(self.vision.status()))
        self.assertTrue(self.vision.paused)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.desk.picker.name)

    def test_inspect_does_not_plan(self):
        self.vision.command("inspect")
        self.vision.pending.set_result(assessment())
        self.desk.tick(1)
        self.assertFalse(self.vision.enabled)
        self.assertIsNone(self.desk.picker.name)

    def test_missing_key(self):
        with (
            patch("vision.read_key", return_value=None),
            self.assertRaises(VisionError),
        ):
            request(lambda: self.fail("No capture needed"), "inspect")

    def test_auth_failure_redacted(self):
        def denied(req):
            self.assertEqual(str(req.url), "https://api.openai.com/v1/responses")
            return httpx2.Response(
                401, json={"error": {"message": "sensitive response"}}
            )

        with (
            patch("vision.read_key", return_value="offline"),
            patch.object(httpx2.HTTPTransport, "handle_request", side_effect=denied),
            self.assertRaises(VisionError) as caught,
        ):
            request(lambda: b"sample", "inspect")
        self.assertNotIn("sensitive", str(caught.exception))
        self.assertIn("authentication", str(caught.exception))

    def test_uncertain_verification_pauses(self):
        self.due()
        self.vision.pending.set_result(assessment())
        self.desk.tick(62)
        self.desk.place("small_box", self.desk.home["small_box"])
        self.desk.tick(63)
        self.vision.pending.set_result(
            assessment(small_box="unclear", pick="wait", grip="none")
        )
        self.desk.tick(64)
        self.assertTrue(self.vision.paused)
        self.desk.tick(65)
        self.assertEqual(len(self.calls), 2)

    def test_sdk_request_and_parse(self):
        def respond(req):
            self.assertEqual(req.url.path, "/v1/responses")
            body = json.loads(req.content)
            self.assertFalse(body["store"])
            self.assertEqual(body["text"]["format"]["type"], "json_schema")
            content = body["input"][0]["content"]
            self.assertEqual(
                [p["type"] for p in content],
                ["input_text", "input_image", "input_image"],
            )
            return httpx2.Response(
                200,
                json={
                    "id": "resp_unit",
                    "object": "response",
                    "created_at": 1,
                    "model": body["model"],
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "id": "msg_unit",
                            "role": "assistant",
                            "status": "completed",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": assessment().model_dump_json(),
                                    "annotations": [],
                                }
                            ],
                        }
                    ],
                },
            )

        with openai.OpenAI(
            api_key="offline",
            http_client=httpx2.Client(transport=httpx2.MockTransport(respond)),
            max_retries=0,
        ) as client:
            self.assertEqual(
                compare(client, b"reference", b"live", "inspect"), assessment()
            )


if __name__ == "__main__":
    unittest.main()
