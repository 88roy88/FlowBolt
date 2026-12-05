"""Tests for WorkPlan dependency analysis and dependency-driven task scheduling."""

from __future__ import annotations

import asyncio

import pytest

from flow44.ai.agents.execute.models import Task, WorkPlan, run_tasks_by_dependency
from flow44.ai.agents.plan.models import ArchitectureDesign, UXDesign


def _make_plan(tasks: list[Task]) -> WorkPlan:
    return WorkPlan(
        id="test",
        summary="test plan",
        architecture=ArchitectureDesign(),
        ux_design=UXDesign(),
        tasks=tasks,
    )


class TestCriticalPathLength:
    def test_no_dependencies(self) -> None:
        plan = _make_plan([Task(id=f"t{i}", title="x", description="", files=[]) for i in range(3)])

        assert plan.critical_path_length() == 1

    def test_linear_chain(self) -> None:
        plan = _make_plan(
            [
                Task(id="t1", title="A", description="", files=[]),
                Task(id="t2", title="B", description="", files=[], depends_on=["t1"]),
                Task(id="t3", title="C", description="", files=[], depends_on=["t2"]),
            ]
        )

        assert plan.critical_path_length() == 3

    def test_diamond_dependency(self) -> None:
        plan = _make_plan(
            [
                Task(id="t1", title="A", description="", files=[]),
                Task(id="t2", title="B", description="", files=[], depends_on=["t1"]),
                Task(id="t3", title="C", description="", files=[], depends_on=["t1"]),
                Task(id="t4", title="D", description="", files=[], depends_on=["t2", "t3"]),
            ]
        )

        assert plan.critical_path_length() == 3

    def test_longest_chain_wins_over_wider_branches(self) -> None:
        plan = _make_plan(
            [
                Task(id="a", title="A", description="", files=[]),
                Task(id="b", title="B", description="", files=[], depends_on=["a"]),
                Task(id="c", title="C", description="", files=[], depends_on=["b"]),
                Task(id="d", title="D", description="", files=[], depends_on=["a"]),
                Task(id="e", title="E", description="", files=[], depends_on=["a"]),
            ]
        )

        assert plan.critical_path_length() == 3

    def test_circular_dependency_terminates(self) -> None:
        plan = _make_plan(
            [
                Task(id="t1", title="A", description="", files=[], depends_on=["t2"]),
                Task(id="t2", title="B", description="", files=[], depends_on=["t1"]),
            ]
        )

        assert plan.critical_path_length() == 2

    def test_empty_plan(self) -> None:
        assert _make_plan([]).critical_path_length() == 0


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
