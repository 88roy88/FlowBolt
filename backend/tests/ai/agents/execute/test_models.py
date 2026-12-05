"""Tests for WorkPlan dependency analysis."""

from __future__ import annotations

from flow44.ai.agents.execute.models import Task, WorkPlan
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
