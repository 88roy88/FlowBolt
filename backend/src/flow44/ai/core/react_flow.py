from __future__ import annotations

import json
import logging
from typing import Any, Generic, TypeVar

from opik import opik_context, track
from pydantic import BaseModel

from flow44.ai.core.flow import Flow
from flow44.ai.core.messages import Message
from flow44.ai.core.opik_utils import add_trace_tags
from flow44.ai.core.provider import complete_chat_with_tools
from flow44.ai.core.tools import ToolExecutor, ToolResult, truncate_tool_args

logger = logging.getLogger(__name__)

_MAX_TRACED_RESULT_LENGTH = 2000


@track(name="tool-call", type="tool", capture_input=False, capture_output=False)  # type: ignore[untyped-decorator]
async def _execute_tool(tools: ToolExecutor, tool_name: str, tool_use_id: str, args: dict[str, Any]) -> ToolResult:
    opik_context.update_current_span(name=tool_name, input=truncate_tool_args(args))
    result = await tools.execute(tool_name, tool_use_id=tool_use_id, **args)
    opik_context.update_current_span(output={"result": str(result.value)[:_MAX_TRACED_RESULT_LENGTH]})
    if result.is_error:
        opik_context.update_current_span(
            error_info={"exception_type": "ToolError", "message": str(result.value), "traceback": ""}
        )
    return result


StateT = TypeVar("StateT", bound=BaseModel)

MALFORMED_TOOL_CALL_CORRECTION = (
    "Your last tool call was malformed text. Call the tool through the tool-calling interface."
)
MAX_ITERATIONS_WRAP_UP = (
    "You have reached the step limit for this turn and cannot call any more tools. "
    "Tell the user briefly what you changed so far and what is still left to do, "
    "and ask them how they would like to proceed."
)
LEAKED_TOOL_CALL_MARKERS = (
    "<invoke name=",
    "｜DSML｜",
    "<tool_call>",
    "<function_calls>",
    "[TOOL_CALLS]",
    "<|python_tag|>",
    '[{"tool_call',
)


def looks_like_leaked_tool_call(text: str) -> bool:
    return any(marker in text for marker in LEAKED_TOOL_CALL_MARKERS)


class ReActFlow(Flow[StateT], Generic[StateT]):
    def __init__(
        self,
        name: str = "react",
        max_iterations: int = 15,
    ) -> None:
        super().__init__(name)
        self.max_iterations = max_iterations
        self.hit_max_iterations = False
        self.wrap_up_failed = False

    async def react_loop(  # noqa: C901
        self,
        messages: list[dict[str, Any] | Message],
        system_prompt: str,
        tools: ToolExecutor,
        model: str | None = None,
        metadata_fn: Any = None,
        emit_fn: Any = None,
    ) -> str:
        working_messages: list[dict[str, Any]] = [m.to_dict() if isinstance(m, Message) else m for m in messages]
        tool_schemas = tools.get_schemas()
        tool_names = [schema["function"]["name"] for schema in tool_schemas]
        last_content = ""
        self.hit_max_iterations = False
        self.wrap_up_failed = False

        for iteration in range(self.max_iterations):
            metadata = (
                metadata_fn(f"react-{iteration}", extra_metadata={"available_tools": tool_names})
                if metadata_fn
                else None
            )

            try:
                logger.info(
                    "[react_loop:%s] Calling LLM | iteration=%d msgs=%d",
                    self.name,
                    iteration,
                    len(working_messages),
                )
                response = await complete_chat_with_tools(
                    messages=working_messages,  # type: ignore[arg-type]
                    system_prompt=system_prompt,
                    tools=tool_schemas,
                    model=model,
                    metadata=metadata,
                )
            except Exception:
                logger.exception(
                    "[react_loop:%s] LLM call failed | iteration=%d msgs=%d last_role=%s",
                    self.name,
                    iteration,
                    len(working_messages),
                    working_messages[-1].get("role") if working_messages else "none",
                )
                raise

            choice = response.choices[0]
            message = choice.message
            last_content = message.content or ""

            if not message.tool_calls and looks_like_leaked_tool_call(last_content):
                logger.warning(
                    "[react_loop:%s] Leaked tool call in text content, asking for retry | iteration=%d model=%s",
                    self.name,
                    iteration,
                    model or "default",
                )
                add_trace_tags(["leaked_tool_call"])
                working_messages.append(Message.assistant(last_content).to_dict())
                working_messages.append(Message.user(MALFORMED_TOOL_CALL_CORRECTION).to_dict())
                last_content = ""
                continue

            if not message.tool_calls:
                return last_content

            assistant_message = message.model_dump()
            working_messages.append(assistant_message)

            raw_assistant_message = dict(assistant_message)
            raw_assistant_message["tool_calls"] = [
                {
                    **tc,
                    "function": {
                        **tc["function"],
                        "arguments": json.dumps(truncate_tool_args(json.loads(tc["function"]["arguments"] or "{}"))),
                    },
                }
                for tc in assistant_message.get("tool_calls") or []
            ]
            if emit_fn:
                await emit_fn(
                    {
                        "type": "react_assistant_turn",
                        "raw_message": raw_assistant_message,
                        "iteration": iteration,
                    }
                )

            for tool_call in message.tool_calls:
                tool_name = tool_call.function.name
                try:
                    args = json.loads(tool_call.function.arguments)
                except json.JSONDecodeError:
                    args = {}

                if emit_fn:
                    step_data = {
                        "tool": tool_name,
                        "args": {k: v for k, v in args.items() if k != "content"},
                        "status": "running",
                        "iteration": iteration,
                    }
                    await emit_fn({"type": "react_step", **step_data})

                result = await _execute_tool(tools, tool_name, tool_call.id, args)
                result_str = str(result.value) if not result.is_error else f"Error: {result.value}"

                if emit_fn:
                    preview = result_str[:200] + "..." if len(result_str) > 200 else result_str
                    event: dict[str, object] = {
                        "type": "react_step",
                        "tool": tool_name,
                        "args": {k: v for k, v in args.items() if k != "content"},
                        "status": "completed",
                        "result_preview": preview,
                        "iteration": iteration,
                        "raw_message": {"role": "tool", "tool_call_id": tool_call.id, "content": preview},
                    }
                    if result.short_preview:
                        event["short_preview"] = result.short_preview
                    await emit_fn(event)

                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": result_str,
                    }
                )

        logger.warning("[%s] Hit max iterations (%d)", self.name, self.max_iterations)
        self.hit_max_iterations = True
        add_trace_tags(["max_iterations"])
        return await self._react_wrap_up(working_messages, system_prompt, tool_schemas, model, metadata_fn)

    async def _react_wrap_up(
        self,
        working_messages: list[dict[str, Any]],
        system_prompt: str,
        tool_schemas: list[dict[str, Any]],
        model: str | None,
        metadata_fn: Any,
    ) -> str:
        """One last tool-less call so the user hears what was done and what is left."""
        working_messages.append(Message.user(MAX_ITERATIONS_WRAP_UP).to_dict())
        metadata = (
            metadata_fn("react-wrap-up", extra_metadata={"available_tools": tool_schemas}) if metadata_fn else None
        )
        try:
            response = await complete_chat_with_tools(
                messages=working_messages,  # type: ignore[arg-type]
                system_prompt=system_prompt,
                tools=tool_schemas,
                model=model,
                metadata=metadata,
                tool_choice="none",
            )
        except Exception:
            logger.exception("[react_loop:%s] Wrap-up call failed", self.name)
            self.wrap_up_failed = True
            return ""

        content: str = response.choices[0].message.content or ""
        if not content.strip() or looks_like_leaked_tool_call(content):
            self.wrap_up_failed = True
            return ""
        return content
