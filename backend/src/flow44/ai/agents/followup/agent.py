import asyncio
import json
import uuid
from contextlib import suppress
from itertools import accumulate
from typing import Any

from opik import track
from pydantic import BaseModel

from flow44.ai.agents._chat_agent import ChatAgent
from flow44.ai.agents.analyze_data_source import fetch_and_analyze_data_source, generate_data_source_files
from flow44.ai.agents.file_diffs import DiffTracker, FileDiff
from flow44.ai.agents.followup.prompts import render_followup
from flow44.ai.agents.project_summary import read_summary_file, update_summary_file
from flow44.ai.core.messages import Message
from flow44.ai.core.react_flow import ReActFlow, looks_like_leaked_tool_call
from flow44.ai.core.tools import ToolExecutor, ToolResult, tool
from flow44.ai.file_safety import FileSafetyError, normalized_path_or_reject
from flow44.config import settings
from flow44.db.chat import ChatMessage, ChatRole, get_messages
from flow44.db.events import get_versions
from flow44.db.project import get_project
from flow44.db.project_data_source import DataSourceContext, update_project_data_sources
from flow44.logic.project_data_sources import list_active_data_sources
from flow44.sandbox.main import PnpmSandbox
from flow44.services.logging import log_bi_event
from flow44.services.logging.helpers import bi_logger

MAX_READ_LINES = 1000
MAX_SUMMARY_DIFF_CHARS = 20000


def _trim_start(history: list[ChatMessage]) -> int:
    run_starts = [i for i, m in enumerate(history) if m.role == ChatRole.user]
    if not run_starts:
        return 0
    budget = settings.AI_HISTORY_CHAR_BUDGET
    sizes = [len(json.dumps(m.raw_message)) if m.raw_message else len(m.content) for m in history]
    suffix_sizes = list(accumulate(reversed(sizes)))[::-1]
    if suffix_sizes[0] <= budget:
        return 0
    return next((i for i in run_starts if suffix_sizes[i] <= budget), run_starts[-1])


def _format_file_safety_error(exc: FileSafetyError) -> str:
    return f"Generated app contract violation: {exc}\nPick an editable app source file."


class FollowUpAgent(ChatAgent):
    def __init__(
        self,
        project_id: str,
        sandbox: PnpmSandbox,
        *,
        user_id: str,
        model: str | None = None,
        trace_id: str | None = None,
        data_source_authorization: str | None = None,
    ) -> None:
        super().__init__(project_id, sandbox, user_id, model=model, trace_id=trace_id)
        self._steps: list[dict[str, Any]] = []
        self._diffs = DiffTracker()
        self._iteration = 0
        self._data_source_authorization = data_source_authorization
        self._executor = self._build_tool_executor()

    def _build_tool_executor(self) -> ToolExecutor:  # noqa: C901, PLR0915
        sandbox = self.sandbox

        # Inline tool implementations - thin wrappers around sandbox
        @tool
        async def grep(pattern: str, file_pattern: str | None = None) -> str | ToolResult:
            """Search the entire codebase for a text or regex pattern using grep.

            Use this to find all occurrences of functions, classes, variables, imports, or any text pattern.
            Much faster than reading files one by one — always prefer this over glob+read for searching code.

            Args:
                pattern: Text or regex pattern to search for (e.g., "useState", "import.*axios", "className=")
                file_pattern: Optional file glob to narrow search (e.g., "*.tsx", "*.css")

            Returns:
                Matching lines with file paths and line numbers
            """
            try:
                matches = await sandbox.grep(pattern, "/", file_pattern, max_results=50)
            except PermissionError as e:
                return f"Error: {e}"
            if not matches:
                return "No matches found."
            value = "\n".join(f"{m.file}:{m.line}:{m.content}" for m in matches)
            return ToolResult(value=value, short_preview=f"Found {len(matches)} match(es).")

        @tool
        async def glob(pattern: str = "*") -> str | ToolResult:
            """Find files matching a glob pattern.

            Args: pattern: A glob pattern to match files (e.g., "*.tsx", "src/**/*.js"). Defaults to "*".

            Returns: A list of file paths matching the pattern, or a message if no files found.
            """
            results = await sandbox.glob(pattern)
            if not results:
                return "No files found matching pattern."
            value = "\n".join(results)
            return ToolResult(value=value, short_preview=f"Found {len(results)} file(s).")

        @tool
        async def read_file(path: str, offset: int = 0, limit: int = MAX_READ_LINES) -> ToolResult:
            """Read file content with line numbers. Always read a file before editing it.

            Args:
                path: File path to read.
                offset: Starting line number (0-based). Defaults to 0 (beginning of file).
                limit: Max number of lines to return. Defaults to 1000, max 1000.
            """
            try:
                content = await sandbox.read_file(path)
            except (FileNotFoundError, PermissionError) as e:
                return ToolResult(value=str(e), is_error=True)
            lines = content.splitlines()
            total = len(lines)
            limit = min(limit, MAX_READ_LINES)
            chunk = lines[offset : offset + limit]
            numbered = [f"{i + offset + 1:4d} | {line}" for i, line in enumerate(chunk)]
            if offset + limit < total:
                numbered.append(f"\n... (showing lines {offset + 1}-{offset + len(chunk)}, file has {total} total)")
            value = "\n".join(numbered)
            return ToolResult(value=value, short_preview=f"Read {len(chunk)} of {total} lines.")

        @tool
        async def write_file(path: str, content: str) -> str:
            """Write the full content of a file, creating it if needed. For small changes, prefer edit_file."""
            try:
                path = normalized_path_or_reject(path)
            except FileSafetyError as exc:
                return _format_file_safety_error(exc)
            await self._write_file_and_emit_diff(self._diffs, path, content)
            return f"OK — wrote {path} ({len(content.splitlines())} lines)"

        @tool
        async def edit_file(path: str, search: str, replace: str) -> str:
            """Apply a targeted search-and-replace edit. The search string must match exactly."""
            try:
                path = normalized_path_or_reject(path)
            except FileSafetyError as exc:
                return _format_file_safety_error(exc)
            try:
                await self._edit_file_and_emit_diff(self._diffs, path, search, replace)
            except FileNotFoundError:
                return f"Error: File not found: {path}"
            except ValueError:
                current = await sandbox.read_file(path)
                lines = current.splitlines()
                snippet = "\n".join(lines[:40])
                if len(lines) > 40:
                    snippet += f"\n... ({len(lines)} lines total)"
                return (
                    f"Error: search string not found in {path}. "
                    f"The search must match exactly (including whitespace).\n\n"
                    f"Current file content:\n```\n{snippet}\n```"
                )
            return f"OK — edited {path}"

        @tool
        async def delete_file(path: str) -> str:
            """Delete a single file that is no longer needed. Directories cannot be deleted."""
            try:
                path = normalized_path_or_reject(path)
            except FileSafetyError as exc:
                return _format_file_safety_error(exc)
            try:
                await self._delete_file_and_record_diff(self._diffs, path)
            except FileNotFoundError:
                return f"Error: File not found: {path}"
            except (IsADirectoryError, PermissionError, UnicodeDecodeError):
                return f"Error: {path} is not a deletable source file. Only single text files can be deleted."
            return f"OK — deleted {path}"

        return ToolExecutor([grep, glob, read_file, write_file, edit_file, delete_file])

    @track(name="followup-agent-run")  # type: ignore[untyped-decorator]
    async def run(self, content: str, data_source_ids: list[str] | None = None) -> None:
        self._setup_trace(["follow-up-agent"])

        new_data_source_contexts: list[DataSourceContext] = []
        existing_data_source_contexts: list[DataSourceContext] = []

        if data_source_ids:
            stored_contexts = await list_active_data_sources(self.project_id, self.sandbox)
            stored_by_id = {ds.data_source_id: ds for ds in stored_contexts}
            await self.emit({"type": "phase", "phase": "fetching_data_sources"})
            try:
                updated_contexts: list[DataSourceContext] = list(
                    await asyncio.gather(
                        *[self._fetch_analyze_and_write(sid, content, stored_by_id.get(sid)) for sid in data_source_ids]
                    )
                )
            except Exception:
                await self.emit({"type": "error", "message": "Failed to fetch required data source data."})
                raise
            new_data_source_contexts = [ctx for ctx in updated_contexts if ctx.data_source_id not in stored_by_id]
            existing_data_source_contexts = [ctx for ctx in updated_contexts if ctx.data_source_id in stored_by_id]
            if updated_contexts:
                await self._persist_data_sources(updated_contexts, stored_contexts)
                bi_logger.data_sources_added(new_data_source_contexts)

        await self.emit({"type": "phase", "phase": "exploring"})
        context, history = await asyncio.gather(
            self._build_context(),
            get_messages(self.project_id),
        )
        messages = self._history_to_messages(history)

        system_prompt = render_followup(
            project_summary=context["summary"],
            file_tree=context["file_tree"],
            new_data_source_contexts=new_data_source_contexts or None,
            existing_data_source_contexts=existing_data_source_contexts or None,
        )

        react_flow: ReActFlow[BaseModel] = ReActFlow(
            name="followup", max_iterations=settings.AI_FOLLOWUP_MAX_ITERATIONS
        )
        answer = await react_flow.react_loop(
            messages=messages,
            system_prompt=system_prompt,
            tools=self._executor,
            model=self.model,
            metadata_fn=lambda step, **kwargs: self._llm_metadata(f"followup-{step}", **kwargs),
            emit_fn=self._emit_react_step,
        )

        if react_flow.hit_max_iterations:
            log_bi_event("agent_max_iterations_reached", agent="followup", max_iterations=react_flow.max_iterations)
            if react_flow.wrap_up_failed:
                await self.emit({"type": "step_limit_reached"})

        if answer:
            await self.emit({"type": "text", "content": answer})

        await self._save_response(answer or "", self._steps)

        await self._emit_file_diffs_summary(self._diffs)

        if diffs := self._diffs.combined_diffs():
            await update_summary_file(
                self.sandbox,
                previous=context["summary"],
                changes=await self._summary_changes(history, answer or "", diffs),
                model=self.model,
                metadata=self._llm_metadata("update_summary"),
            )

        self._set_trace_output(
            {
                "answer": answer or "",
                "steps": len(self._steps),
                "hit_max_iterations": react_flow.hit_max_iterations,
            }
        )

        # TODO: do we need both events?
        await self.emit({"type": "phase", "phase": "complete"})
        await self.emit({"type": "action_complete"})

    async def _fetch_analyze_and_write(
        self, sid: str, user_content: str, stored: DataSourceContext | None
    ) -> DataSourceContext:
        ctx = await fetch_and_analyze_data_source(
            sid,
            user_content,
            self._data_source_authorization,
            self.model,
            self._llm_metadata,
        )
        if stored is not None:
            # The app imports the module by this name, so it stays even if the package was renamed.
            ctx.sanitized_name = stored.sanitized_name
        await self._write_data_source_module(ctx)
        return ctx

    async def _write_data_source_module(self, ctx: DataSourceContext) -> None:
        files = generate_data_source_files(ctx)
        ctx.module_path = next(iter(files))

        for path, content in files.items():
            await self._write_file_and_emit_diff(self._diffs, path, content)

    def _history_to_messages(self, history: list[ChatMessage]) -> list[dict[str, Any] | Message]:
        messages: list[dict[str, Any] | Message] = []

        for m in history[_trim_start(history) :]:
            if m.role == ChatRole.user:
                messages.append(Message.user(m.content))
            elif m.raw_message is not None:
                messages.append(m.raw_message)
            elif m.role == ChatRole.assistant and m.content.strip() and not looks_like_leaked_tool_call(m.content):
                messages.append(Message.assistant(m.content))

        return messages

    async def _persist_data_sources(
        self, updated_contexts: list[DataSourceContext], stored: list[DataSourceContext]
    ) -> None:
        by_id: dict[tuple[str, str], DataSourceContext] = {(ds.type, ds.data_source_id): ds for ds in stored}
        for ctx in updated_contexts:
            by_id[(ctx.type, ctx.data_source_id)] = ctx
        await update_project_data_sources(self.project_id, list(by_id.values()))

    async def _summary_changes(self, history: list[ChatMessage], answer: str, diffs: list[FileDiff]) -> str:
        ai_versions = [v for v in await get_versions(self.project_id) if v.payload.get("author") == "ai"]
        since = ai_versions[-1].payload["_ts"] if ai_versions else ""
        requests = "\n".join(m.content for m in history if m.role == ChatRole.user and m.created_at > since)
        changed = "\n".join(f"{d.path}\n{d.diff}" for d in diffs)[:MAX_SUMMARY_DIFF_CHARS]
        return f"User requests:\n{requests}\n\nAssistant answer:\n{answer}\n\nChanged files:\n{changed}"

    async def _build_context(self) -> dict[str, Any]:
        summary = await read_summary_file(self.sandbox)
        if summary is None:
            summary = ""
            project = await get_project(self.project_id)
            if project and project.summary:
                with suppress(json.JSONDecodeError, AttributeError):
                    data = json.loads(project.summary)
                    summary = (
                        f"{data.get('summary', '')}\n"
                        f"Tech stack: {', '.join(data.get('tech_stack', []))}\n"
                        f"Features: {', '.join(data.get('features', []))}\n"
                    )

        try:
            file_entries = await self.sandbox.list_files()
            file_tree = self._format_file_tree(file_entries)
        except Exception:
            file_tree = "(unable to list files)"

        return {"summary": summary, "file_tree": file_tree}

    async def _emit_react_step(self, event: dict[str, Any]) -> None:
        if event["type"] == "react_assistant_turn":
            self._iteration = event["iteration"]
            self._steps.append(
                {
                    "id": str(uuid.uuid4()),
                    "type": "assistant_turn",
                    "raw_message": event["raw_message"],
                    "iteration": self._iteration,
                }
            )
        elif event["type"] == "react_step":
            self._iteration = event["iteration"]
            step_data = {
                "tool": event["tool"],
                "args": event.get("args", {}),
                "status": event["status"],
                "iteration": self._iteration,
            }
            if event["status"] == "completed":
                step_data["result_preview"] = event.get("result_preview", "")
                self._steps.append(
                    {
                        "id": str(uuid.uuid4()),
                        "tool": event["tool"],
                        "args": event.get("args", {}),
                        "status": "completed",
                        "result_preview": event.get("result_preview", ""),
                        "short_preview": event.get("short_preview", ""),
                        "iteration": self._iteration,
                        "raw_message": event["raw_message"],
                    }
                )
            await self.emit({"type": "followup_step", **step_data})

    # TODO: feels like a general utils that should go out.
    def _format_file_tree(self, entries: list[Any], indent: int = 0) -> str:
        lines = []
        for entry in entries:
            prefix = "  " * indent
            if entry.is_directory:
                lines.append(f"{prefix}{entry.name}/")
                if entry.children:
                    lines.append(self._format_file_tree(entry.children, indent + 1))
            else:
                lines.append(f"{prefix}{entry.name}")
        return "\n".join(lines)

    # TODO: think about cases where the follow up is a big request that requires maybe recall the build agent.
