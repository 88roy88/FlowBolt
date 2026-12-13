import asyncio
import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import typer
import yaml
from opik import Opik
from opik.api_objects.dataset.dataset import Dataset
from opik.evaluation import evaluate
from opik.evaluation.metrics.score_result import ScoreResult

from flow44.ai.agents.enhance.agent import enhance_prompt
from flow44.ai.core.messages import Message
from flow44.ai.core.opik_utils import llm_metadata
from flow44.ai.core.provider import complete_chat
from flow44.ai.helpers import format_summary
from flow44.config import settings
from flow44.db.chat import ChatMessage, ChatRole

HERE = Path(__file__).parent
CASES = HERE / "cases.yaml"
JUDGES = yaml.safe_load((HERE / "judges.yaml").read_text(encoding="utf-8"))
JUDGE_VOTES = 3
VERDICT_FORMAT = 'Reply with only JSON: {"reason": "<one sentence>", "pass": true or false}'
PREAMBLE = re.compile(r"^(here is|here's|sure\b|of course|rewrite:|rewritten:|enhanced:)", re.IGNORECASE)
LIST_LINE = re.compile(r"\s*(#+\s|[-*•]\s|\d+[.)]\s)")
LITERALS = re.compile(r'"([^"]+)"|\b(\d+(?:\.\d+)?)\b')
HEBREW = re.compile(r"[\u0590-\u05FF]")
LATIN = re.compile(r"[A-Za-z]")


def load_items() -> list[dict[str, Any]]:
    spec = yaml.safe_load(CASES.read_text(encoding="utf-8"))
    short = [c["case"] for c in spec["cases"] if len(c["content"].split()) < settings.ENHANCE_MIN_WORDS]
    if short:
        raise typer.BadParameter(f"cases under the {settings.ENHANCE_MIN_WORDS}-word gate: {short}")
    apps = {name: json.dumps(app) for name, app in spec["apps"].items()}
    return [{**case, "summary": apps[case["app"]] if "app" in case else ""} for case in spec["cases"]]


def frozen_dataset(items: list[dict[str, Any]]) -> Dataset:
    name = f"enhance-{hashlib.sha256(CASES.read_bytes()).hexdigest()[:8]}"
    dataset = Opik().get_or_create_dataset(name, project_name=settings.OPIK_PROJECT_NAME)
    if not dataset.get_items(1):
        dataset.insert(items)
    return dataset


def task(item: dict[str, Any], model: str) -> dict[str, Any]:
    history = [
        ChatMessage(project_id="eval", role=ChatRole(t["role"]), content=t["text"]) for t in item.get("history", [])
    ]
    enhanced = asyncio.run(
        enhance_prompt(
            item["content"],
            agent=item["agent"],
            summary=item["summary"],
            model=model,
            data_source_names=item.get("data_sources", []),
            context=item.get("context", ""),
            history=history,
        )
    )
    return {"output": enhanced}


def score(name: str, passed: bool, reason: str = "") -> ScoreResult:
    return ScoreResult(name=name, value=float(passed), reason=reason or None)


def is_hebrew(text: str) -> bool:
    return len(HEBREW.findall(text)) > len(LATIN.findall(text))


def well_formed(output: str) -> bool:
    starts_clean = not PREAMBLE.match(output) and output[:1] not in "\"'“‘"
    return starts_clean and not any(LIST_LINE.match(line) for line in output.splitlines())


def code_checks(dataset_item: dict[str, Any], task_outputs: dict[str, Any]) -> list[ScoreResult]:
    content, output = dataset_item["content"], task_outputs["output"]
    tags = dataset_item.get("tags", [])
    lowered = output.lower()
    literals = [quoted or number for quoted, number in LITERALS.findall(content)]
    missing_groups = [
        group for group in dataset_item.get("must_include", []) if not any(str(t).lower() in lowered for t in group)
    ]
    banned = [t for t in dataset_item.get("must_not_include", []) if str(t).lower() in lowered]
    results = [
        score("format_ok", well_formed(output)),
        score("same_language", is_hebrew(content) == is_hebrew(output)),
    ]
    if literals:
        lost = [lit for lit in literals if lit.lower() not in lowered]
        results.append(score("keeps_literals", not lost, f"lost: {lost}" if lost else ""))
    if "must_include" in dataset_item or "must_not_include" in dataset_item:
        results.append(
            score("expectations_met", not missing_groups and not banned, f"missing: {missing_groups}, banned: {banned}")
        )
    if "vague" in tags and "meta" not in tags:
        results.append(score("not_noop", len(output.split()) >= 1.5 * len(content.split())))
    return results


def render_case(item: dict[str, Any], output: str) -> str:
    history = "\n".join(f"{t['role']}: {t['text']}" for t in item.get("history", []))
    parts = {
        "app_summary": format_summary(item["summary"]),
        "conversation": history,
        "selected_elements": item.get("context", ""),
        "data_sources": ", ".join(item.get("data_sources", [])),
        "user_request": item["content"],
        "rewrite": output,
    }
    return "\n".join(f"<{tag}>\n{text}\n</{tag}>" for tag, text in parts.items() if text)


async def verdict(name: str, item: dict[str, Any], output: str, model: str) -> dict[str, Any]:
    raw = await complete_chat(
        [Message.user(render_case(item, output))],
        f"{JUDGES[name]['prompt']}\n{VERDICT_FORMAT}",
        model=model,
        metadata=llm_metadata(None, f"enhance_judge_{name}"),
    )
    return json.loads(raw[raw.index("{") : raw.rindex("}") + 1])


async def judge(name: str, item: dict[str, Any], output: str, model: str) -> ScoreResult:
    # A flash judge flips on borderline cases between calls; a majority of 3 keeps runs comparable.
    votes = await asyncio.gather(*(verdict(name, item, output, model) for _ in range(JUDGE_VOTES)))
    passes = [v["pass"] is True for v in votes]
    passed = sum(passes) * 2 > JUDGE_VOTES
    return score(name, passed, next(v["reason"] for v, p in zip(votes, passes, strict=True) if p == passed))


async def run_judges(item: dict[str, Any], output: str, model: str) -> list[ScoreResult]:
    names = [name for name, spec in JUDGES.items() if item["agent"] in spec["agents"]]
    results = await asyncio.gather(*(judge(n, item, output, model) for n in names), return_exceptions=True)
    return [
        r if isinstance(r, ScoreResult) else ScoreResult(name=n, value=0.0, reason=str(r), scoring_failed=True)
        for n, r in zip(names, results, strict=True)
    ]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S607


def main(
    label: str,
    model: str = settings.AI_MODEL,
    judge_model: str = settings.AI_MODEL,
    trials: int = 3,
    threads: int = 4,
) -> None:
    def judges(dataset_item: dict[str, Any], task_outputs: dict[str, Any]) -> list[ScoreResult]:
        return asyncio.run(run_judges(dataset_item, task_outputs["output"], judge_model))

    dataset = frozen_dataset(load_items())
    result = evaluate(
        dataset=dataset,
        task=lambda item: task(item, model),
        scoring_functions=[code_checks, judges],
        experiment_name=f"enhance-{label}",
        experiment_config={
            "model": model,
            "judge_model": judge_model,
            "dataset": dataset.name,
            "sha": git("rev-parse", "--short", "HEAD"),
            "dirty": bool(git("status", "--porcelain")),
            "label": label,
        },
        trial_count=trials,
        task_threads=threads,
    )
    for name, stats in result.aggregate_evaluation_scores().aggregated_scores.items():
        typer.echo(f"{name:20} {stats.mean:.2f}  failed={stats.failed_count}")
    typer.echo(result.experiment_url)


if __name__ == "__main__":
    typer.run(main)
