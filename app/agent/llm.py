"""What the investigator needs from an LLM. Tests use a fake one, so they need no API key."""

from dataclasses import dataclass
from typing import Any, Protocol

from app.agent.tools import Tool


class LlmError(Exception):
    """The LLM gave no usable answer. The message is a short code without customer data."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Any


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class Reply:
    """Either tool calls, or the text of the final report."""

    text: str
    calls: tuple[ToolCall, ...] = ()


class Conversation(Protocol):
    def send(self, message: str | list[ToolResult]) -> Reply: ...


class Llm(Protocol):
    model: str

    def start(self, system: str, tools: tuple[Tool, ...], report_schema: dict) -> Conversation: ...
