"""RUA history feedback for a human-driven hardware restoration loop.

No motion, session creation, camera access or automatic model requests.
"""

import asyncio
import json
import logging
import math
import re
import time
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID, uuid4

from hebbian_rua import (
    HttpError,
    JobTraceContext,
    RuaClient,
    TaskOutcome,
    jobs_traced_with,
)
from hebbian_rua.client.contract.server_api import AgentHistoryEvent, HistoryQuery

LOG = logging.getLogger(__name__)
OBJECTS = {"small_box", "long_box", "tape_roll", "t_piece"}
WINDOW = 6
HISTORY_ERRORS = (HttpError, OSError, ValueError, RuntimeError)


class Outcome(StrEnum):
    VERIFIED = "verified_home"
    MISSED = "missed_grasp"
    DROPPED = "dropped"
    MISPLACED = "misplaced"
    UNCERTAIN = "unverified"
    ABORTED = "aborted"


@dataclass(frozen=True)
class Setup:
    robot_id: str
    arm: str
    calibration: str

    def description(self, item: str) -> str:
        if item not in OBJECTS:
            raise ValueError("Unknown restoration object")
        for label in (self.arm, self.calibration):
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", label):
                raise ValueError("Use short arm and calibration labels")
        if str(UUID(self.robot_id)) != self.robot_id:
            raise ValueError("Expected the canonical RUA robot ID")
        return f"deskrestore v1 {self.robot_id} {self.arm} {self.calibration} {item}"


async def _outcome(server, task_id):
    # The SDK can also return older/future event shapes. Never forward their
    # contents, model turns, task descriptions or human-entered diagnostics.
    after = "0"
    while True:
        page = await server.read_task_history_events(task_id, after)
        for entry in page.events:
            if entry.task_id != task_id or entry.event.kind != "task_finished":
                continue
            event = entry.event
            try:
                result = Outcome(event.detail)
            except (AttributeError, ValueError):
                return Outcome.UNCERTAIN
            if result == Outcome.VERIFIED and event.outcome != TaskOutcome.succeeded:
                return Outcome.UNCERTAIN
            return result
        if not page.next_after or int(page.next_after) <= int(after):
            return Outcome.UNCERTAIN
        after = page.next_after


def _trace_summary(trace, arm):
    run = trace.run
    if not run or run.arms != [arm]:
        return None
    errors = []
    stopped_short = False
    sequence = []
    for step in run.steps:
        for command in step:
            if command.arm != arm:
                return None
            phase = command.record.phase
            if phase.kind != "finished":
                continue
            sequence.append(command.record.command.kind)
            gripper = phase.completion.gripper
            if (gripper and gripper.kind == "stopped_short") or (
                command.record.command.kind == "gripper"
                and phase.completion.outcome == "stopped_short"
            ):
                stopped_short = True
            if phase.achieved is not None:
                error = phase.achieved.position_error_meters
                if error is not None and math.isfinite(error):
                    errors.append(round(error * 1000, 1))
    result = {"gripper_stopped_short": stopped_short, "last_commands": sequence[-8:]}
    if errors:
        result["max_tool_error_mm"] = max(errors)
    if run.phase.state == "stopped":
        result["stopped_at_step"] = run.phase.failure.step
        result["failure_stage"] = run.phase.failure.stage
        if reason := getattr(run.phase.failure, "reason", None):
            result["reason"] = reason.value
    return result


async def _attempt_summary(server, setup, task, jobs):
    result = await _outcome(server, task.task_id)
    evidence = {"outcome": result.value, "jobs": len(jobs)}
    evidence["stopped"] = sum(
        bool(j.phase and j.phase.state == "stopped") for j in jobs
    )
    evidence["rejected"] = sum(j.rejection is not None for j in jobs)
    evidence["completed"] = sum(
        bool(j.phase and j.phase.state == "completed") for j in jobs
    )
    # Inspect the most recent stopped job if present, otherwise the latest
    # executed job. Use only typed, scalar feedback for the selected arm.
    executed = [
        j
        for j in jobs
        if j.phase and j.phase.state in ("stopped", "completed", "canceled")
    ]
    if executed:
        job = next((j for j in executed if j.phase.state == "stopped"), executed[0])
        trace = await server.inspect_execution_trace(job.run_id)
        context = trace.submission.trace_context
        if trace.run_id != job.run_id or not context or context.task_id != task.task_id:
            return None
        summary = _trace_summary(trace, setup.arm)
        if summary is None:
            return None
        evidence.update(summary)
    return evidence


async def read_history(server: RuaClient, setup: Setup, item: str):
    """Read matching RUA tasks, grouped by restoration rather than job count."""
    description = setup.description(item)
    try:
        async with asyncio.timeout(5):
            matches = await server.search_history(
                HistoryQuery(robot_id=setup.robot_id, text=description)
            )
            grouped = {}
            for job in matches.jobs:
                if job.robot_id == setup.robot_id and job.task_id:
                    grouped.setdefault(job.task_id, []).append(job)
            tasks = {
                t.task_id: t
                for t in matches.tasks
                if t.description == description and t.task_id in grouped
            }
            recent = sorted(
                tasks.values(), key=lambda t: int(t.last_event_unix_nano), reverse=True
            )[:WINDOW]
            rows = await asyncio.gather(
                *(
                    _attempt_summary(server, setup, t, grouped[t.task_id])
                    for t in recent
                ),
                return_exceptions=True,
            )
            return {
                "recent": [row for row in rows if isinstance(row, dict)],
                "partial": matches.truncated
                or any(not isinstance(row, dict) for row in rows),
            }
    except HISTORY_ERRORS:
        # RUA errors can contain free text. Keep them out of model input and logs.
        LOG.warning("RUA restoration history unavailable")
        return {"recent": [], "partial": True}


def _guidance(history):
    if not history["recent"]:
        return "No usable RUA restoration history. Use fresh observations and the approved procedure."
    counts = Counter(row["outcome"] for row in history["recent"])
    checks = []
    if counts[Outcome.MISSED] or counts[Outcome.DROPPED]:
        checks.append("Explicitly check the grip and lift before transfer.")
    if counts[Outcome.MISPLACED]:
        checks.append("Recheck destination clearance and verify the final view.")
    if any(
        counts[key] >= 2 for key in (Outcome.MISSED, Outcome.DROPPED, Outcome.MISPLACED)
    ):
        checks.append(
            "Flag the repeated failure for driver review before another attempt."
        )
    return (
        "Previous RUA restorations for this object and setup, newest first. "
        "Prefer patterns from verified_home attempts when consistent with the current view. "
        "Only verified_home confirms placement. Commands and tool error describe one "
        "sampled job per attempt, prioritizing a stopped job. "
        "A short gripper stop "
        "alone does not confirm a grasp. Tool error is not object placement error. "
        "Never reuse old coordinates, change taught poses or override live checks based on history. "
        + " ".join(checks)
        + "\n"
        + json.dumps(history, separators=(",", ":"))
    )


@dataclass
class Attempt:
    history: dict
    outcome: Outcome = Outcome.UNCERTAIN
    history_saved: bool = False

    async def plan(self, client, *, instructions: str, **options):
        """Include the feedback in an existing OpenAI Responses planning call."""
        return await client.responses.create(
            instructions=instructions + "\n\n" + _guidance(self.history),
            **(options | {"store": False}),
        )


async def _record(server, task_id, event):
    payload = AgentHistoryEvent.model_validate(
        {
            "task_id": task_id,
            "event_id": str(uuid4()),
            "occurred_unix_nano": str(time.time_ns()),
            "event": event,
        }
    )
    try:
        async with asyncio.timeout(3):
            await server.record_agent_history_event(payload)
        return True
    except HISTORY_ERRORS:
        LOG.warning("RUA could not save restoration feedback")
        return False


@asynccontextmanager
async def restoration(server: RuaClient, setup: Setup, item: str):
    """Wrap one driver-managed restoration. Only writes start/finish history events."""
    history = await read_history(server, setup, item)
    attempt = Attempt(history)
    task_id = str(uuid4())
    started = await _record(
        server,
        task_id,
        {"kind": "task_started", "description": setup.description(item)},
    )
    outcome = Outcome.ABORTED
    try:
        with jobs_traced_with(JobTraceContext(task_id=task_id)):
            yield attempt
            outcome = Outcome(attempt.outcome)
    finally:
        status = {
            Outcome.VERIFIED: TaskOutcome.succeeded,
            Outcome.UNCERTAIN: TaskOutcome.unknown,
            Outcome.ABORTED: TaskOutcome.abandoned,
        }.get(outcome, TaskOutcome.failed)
        finished = await _record(
            server,
            task_id,
            {"kind": "task_finished", "outcome": status, "detail": outcome.value},
        )
        attempt.history_saved = started and finished
