"""Offline round trips through RUA 0.2.7's actual history contract."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from hebbian_rua import ExecutionTrace
from hebbian_rua.client.contract.server_api import AgentHistoryPage, HistoryMatches
from hebbian_rua.client.server_types import active_job_trace

from app.restoration_history import Outcome, Setup, read_history, restoration


def trace(task_id, run_id, phase, arm="arm"):
    return ExecutionTrace.model_validate(
        {
            "run_id": run_id,
            "server_instance_id": "instance",
            "submitted_unix_nano": "1",
            "recordings": [],
            "submission": {
                "purpose": "private operator text",
                "request": {
                    "kind": "interactive",
                    "arm": arm,
                    "await_first_admission": False,
                    "expected_revisions": {},
                },
                "request_fingerprint": "private fingerprint",
                "trace_context": {"task_id": task_id},
            },
            "run": {
                "id": run_id,
                "arms": [arm],
                "phase": phase,
                "compilation_id": None,
                "continuation": None,
                "requested_steps": [],
                "steps": [
                    [
                        {
                            "arm": arm,
                            "record": {
                                "accepted_unix_nano": "1",
                                "checkpoints": [],
                                "command_id": "c",
                                "command": {
                                    "kind": "gripper",
                                    "joint_speed": 0.3,
                                    "stream_command_id": None,
                                    "target_angle_radians": 0.1,
                                },
                                "label": "private label",
                                "trace_context": None,
                                "phase": {
                                    "kind": "finished",
                                    "achieved": {
                                        "joint_error_radians": None,
                                        "joint_errors_radians": None,
                                        "joints": [],
                                        "orientation": None,
                                        "orientation_error_radians": None,
                                        "position": None,
                                        "position_error_meters": 0.0032,
                                        "quaternion": None,
                                        "sampled_at": 1.0,
                                    },
                                    "completion": {
                                        "detail": "private diagnostic",
                                        "finished_unix_nano": "2",
                                        "gripper": {
                                            "kind": "stopped_short",
                                            "measured_angle_radians": 0.2,
                                            "target_angle_radians": 0.1,
                                        },
                                        "outcome": "stopped_short",
                                    },
                                },
                            },
                        }
                    ]
                ],
            },
        }
    )


class FakeServer:
    def __init__(self, setup):
        self.setup = setup
        self.events = {}
        self.traces = {}

    async def record_agent_history_event(self, event):
        self.events.setdefault(event.task_id, []).append(event.model_dump(mode="json"))

    def capture_job(self, phase=None, arm="arm"):
        task = active_job_trace().task_id
        key = str(uuid4())
        self.traces[key] = trace(task, key, phase or {"state": "completed"}, arm)

    async def search_history(self, query):
        # Include unrelated tasks so that client-side filtering is also tested.
        assert query.robot_id == self.setup.robot_id
        return HistoryMatches.model_validate(
            {
                "truncated": False,
                "tasks": [
                    {
                        "task_id": task,
                        "description": events[0]["event"]["description"],
                        "last_event_unix_nano": events[-1]["occurred_unix_nano"],
                    }
                    for task, events in self.events.items()
                ],
                "jobs": [
                    {
                        "task_id": t.submission.trace_context.task_id,
                        "run_id": t.run_id,
                        "robot_id": self.setup.robot_id,
                        "phase": t.run.phase,
                        "submitted_unix_nano": "1",
                    }
                    for t in self.traces.values()
                ],
            }
        )

    async def read_task_history_events(self, task_id, after):
        # One event per page to exercise cursor handling.
        i = int(after)
        events = self.events[task_id]
        return AgentHistoryPage.model_validate(
            {
                "events": events[i : i + 1],
                "next_after": str(i + 1) if i + 1 < len(events) else None,
            }
        )

    async def inspect_execution_trace(self, run_id):
        return self.traces[run_id]


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup = Setup(str(uuid4()), "arm", "desk1")
        self.server = FakeServer(self.setup)

    async def test_next_plan_reads_feedback_without_raw_logs(self):
        async with restoration(self.server, self.setup, "small_box") as first:
            self.assertEqual(first.history["recent"], [])
            self.server.capture_job()
            self.server.capture_job(
                {
                    "state": "stopped",
                    "failure": {
                        "step": 2,
                        "stage": "execution",
                        "detail": "private failure",
                    },
                }
            )
            first.outcome = Outcome.DROPPED
        self.assertTrue(first.history_saved)
        self.assertIsNone(active_job_trace())
        create = AsyncMock()
        client = SimpleNamespace(responses=SimpleNamespace(create=create))
        async with restoration(self.server, self.setup, "small_box") as second:
            (row,) = second.history["recent"]
            self.assertEqual((row["jobs"], row["stopped"], row["completed"]), (2, 1, 1))
            self.assertEqual(row["failure_stage"], "execution")
            self.assertEqual(row["max_tool_error_mm"], 3.2)
            self.assertTrue(row["gripper_stopped_short"])
            await second.plan(
                client, model="offline", instructions="Test instructions", input="test"
            )
            self.server.capture_job()
            second.outcome = Outcome.VERIFIED
        create.assert_awaited_once()
        args = create.await_args.kwargs
        self.assertFalse(args["store"])
        self.assertIn('"outcome":"dropped"', args["instructions"])
        self.assertIn("check the grip and lift", args["instructions"])
        self.assertNotIn("private", args["instructions"])
        self.assertNotIn(self.setup.robot_id, args["instructions"])
        rows = (await read_history(self.server, self.setup, "small_box"))["recent"]
        self.assertEqual([r["outcome"] for r in rows], ["verified_home", "dropped"])

    async def test_repeated_misplacement_changes_advice(self):
        for _ in range(2):
            async with restoration(self.server, self.setup, "small_box") as attempt:
                self.server.capture_job()
                attempt.outcome = Outcome.MISPLACED
        client = SimpleNamespace(responses=SimpleNamespace(create=AsyncMock()))
        async with restoration(self.server, self.setup, "small_box") as attempt:
            await attempt.plan(
                client, instructions="Test", model="offline", input="test"
            )
        prompt = client.responses.create.await_args.kwargs["instructions"]
        self.assertIn("Recheck destination clearance", prompt)
        self.assertIn("driver review", prompt)
        self.assertNotIn("check the grip and lift", prompt)

    async def test_completed_job_is_not_verification(self):
        async with restoration(self.server, self.setup, "tape_roll"):
            self.server.capture_job()
        rows = (await read_history(self.server, self.setup, "tape_roll"))["recent"]
        self.assertEqual(rows[0]["outcome"], "unverified")

    async def test_different_object_calibration_and_arm_do_not_mix(self):
        async with restoration(self.server, self.setup, "long_box"):
            self.server.capture_job()
        other = Setup(self.setup.robot_id, "arm", "desk2")
        self.assertFalse((await read_history(self.server, other, "long_box"))["recent"])
        self.assertFalse(
            (await read_history(self.server, self.setup, "small_box"))["recent"]
        )
        async with restoration(self.server, self.setup, "t_piece"):
            self.server.capture_job(arm="other")
        self.assertFalse(
            (await read_history(self.server, self.setup, "t_piece"))["recent"]
        )

    async def test_aborted_attempt_never_saves_exception_text(self):
        with self.assertRaises(RuntimeError):
            async with restoration(self.server, self.setup, "small_box") as attempt:
                self.server.capture_job()
                attempt.outcome = Outcome.VERIFIED
                raise RuntimeError("private exception")
        self.assertNotIn("private exception", str(self.server.events))
        self.assertEqual(
            (await read_history(self.server, self.setup, "small_box"))["recent"][0][
                "outcome"
            ],
            "aborted",
        )

    async def test_missing_history_reports_partial_and_redacts_errors(self):
        self.server.search_history = AsyncMock(
            side_effect=ConnectionError("private server error")
        )
        self.server.record_agent_history_event = AsyncMock(
            side_effect=ConnectionError("private write error")
        )
        with self.assertLogs("app.restoration_history") as logs:
            async with restoration(self.server, self.setup, "small_box") as attempt:
                self.assertEqual(attempt.history, {"partial": True, "recent": []})
            self.assertFalse(attempt.history_saved)
        self.assertNotIn("private", str(logs.output))
