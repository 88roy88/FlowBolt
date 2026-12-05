"""Tests for dependency-driven task scheduling."""

from __future__ import annotations

import asyncio

import pytest

from flow44.ai.agents.execute.models import Task, run_tasks_by_dependency


def _task(task_id: str, *depends_on: str) -> Task:
    return Task(id=task_id, title=task_id, description="", files=[], depends_on=list(depends_on))


@pytest.mark.asyncio
async def test_task_starts_when_its_own_dependencies_finish_not_when_the_layer_does() -> None:
    """t3 depends only on the fast t1, so it must not wait for the slow t2 in the same layer."""
    events: list[str] = []
    t2_gate = asyncio.Event()

    async def run(task: Task) -> None:
        events.append(f"start:{task.id}")
        if task.id == "t2":
            await t2_gate.wait()
        elif task.id == "t3":
            t2_gate.set()
        events.append(f"end:{task.id}")

    # Would deadlock under layer-by-layer execution: t3 would never start while t2 waits for it.
    await asyncio.wait_for(
        run_tasks_by_dependency([_task("t1"), _task("t2"), _task("t3", "t1")], run),
        timeout=2,
    )

    assert events.index("start:t3") < events.index("end:t2")


@pytest.mark.asyncio
async def test_dependent_runs_only_after_dependency_finishes() -> None:
    order: list[str] = []

    async def run(task: Task) -> None:
        order.append(f"start:{task.id}")
        await asyncio.sleep(0.01)
        order.append(f"end:{task.id}")

    await run_tasks_by_dependency([_task("b", "a"), _task("a")], run)

    assert order == ["start:a", "end:a", "start:b", "end:b"]


@pytest.mark.asyncio
async def test_cycle_runs_remaining_tasks_instead_of_hanging() -> None:
    ran: list[str] = []

    async def run(task: Task) -> None:
        ran.append(task.id)

    await asyncio.wait_for(run_tasks_by_dependency([_task("a", "b"), _task("b", "a")], run), timeout=2)

    assert sorted(ran) == ["a", "b"]


@pytest.mark.asyncio
async def test_error_cancels_running_tasks_and_propagates() -> None:
    cancelled = asyncio.Event()

    async def run(task: Task) -> None:
        if task.id == "bad":
            raise RuntimeError("boom")
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    with pytest.raises(RuntimeError, match="boom"):
        await run_tasks_by_dependency([_task("slow"), _task("bad")], run)

    assert cancelled.is_set()
