"""Pydantic models for ExecuteAgent: tasks, work plan, and project summary."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel, Field

from flow44.ai.agents.plan.models import ArchitectureDesign, UXDesign


class Task(BaseModel):
    """A single task in the work plan."""

    id: str
    title: str
    description: str
    files: list[str]
    depends_on: list[str] = Field(default_factory=list)
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    error: str | None = None


class WorkPlan(BaseModel):
    """Complete work plan with tasks and execution order."""

    id: str
    summary: str
    architecture: ArchitectureDesign
    ux_design: UXDesign
    tasks: list[Task]

    def critical_path_length(self) -> int:
        """Number of tasks in the longest dependency chain.

        Tasks on that chain must run one after another, so it bounds how much parallelism can help.
        A dependency cycle is cut at the edge that closes it, so this always terminates.
        """
        by_id = {t.id: t for t in self.tasks}
        depth: dict[str, int] = {}
        in_progress: set[str] = set()

        def chain_ending_at(task_id: str) -> int:
            if task_id in depth:
                return depth[task_id]
            in_progress.add(task_id)
            longest_dependency = max(
                (chain_ending_at(dep) for dep in by_id[task_id].depends_on if dep in by_id and dep not in in_progress),
                default=0,
            )
            in_progress.discard(task_id)
            depth[task_id] = longest_dependency + 1
            return depth[task_id]

        return max((chain_ending_at(task_id) for task_id in by_id), default=0)


async def run_tasks_by_dependency(tasks: list[Task], run: Callable[[Task], Awaitable[None]]) -> None:
    """Run tasks concurrently, starting each one as soon as its own dependencies have finished.

    Unlike layer-by-layer execution, a slow task only delays the tasks that depend on it.
    A task counts as finished once ``run`` returns, whatever it did. If the remaining tasks
    can never become ready (a dependency cycle), they all start together.
    If ``run`` raises, the tasks still running are cancelled and the error propagates.
    """
    pending = {task.id: task for task in tasks}
    finished_ids: set[str] = set()
    running: dict[asyncio.Task[None], Task] = {}

    try:
        while pending or running:
            ready = [t for t in pending.values() if all(dep in finished_ids for dep in t.depends_on)]
            if not ready and not running:
                ready = list(pending.values())
            for task in ready:
                del pending[task.id]
                running[asyncio.ensure_future(run(task))] = task

            done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for future in done:
                finished_ids.add(running.pop(future).id)
                future.result()
    finally:
        for future in running:
            future.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)


class ProjectSummary(BaseModel):
    """Project summary generated after execution."""

    summary: str = ""
    tech_stack: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    file_overview: dict[str, str] = Field(default_factory=dict)
