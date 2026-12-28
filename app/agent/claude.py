"""The real LLM: Claude. To use another provider, write a second class like this one."""

import anthropic

from app.agent.llm import Conversation, LlmError, Reply, ToolCall, ToolResult
from app.agent.tools import Tool

MAX_TOKENS = 16_000
TIMEOUT_SECONDS = 120.0

# If one of these declines a request for safety reasons, the API lets another model answer.
# Questions about fraud can look suspicious to a filter. Other models do not accept the option.
WITH_FALLBACK = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-6",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-6",
    "claude-sonnet-5-5",
}
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


class Claude:
    def __init__(self, api_key: str, model: str, **options) -> None:
        self.model = model
        self._client = anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_SECONDS, **options)

    def start(self, system: str, tools: tuple[Tool, ...], report_schema: dict) -> Conversation:
        settings = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "strict": True,
                    "input_schema": {"required": [], **tool.input.model_json_schema()},
                }
                for tool in tools
            ],
            "output_config": {
                "effort": "medium",
                "format": {"type": "json_schema", "schema": report_schema},
            },
            # Each step repeats the conversation so far, which is much cheaper from the cache.
            "cache_control": {"type": "ephemeral"},
            **(FALLBACK if self.model in WITH_FALLBACK else {}),
        }
        return ClaudeConversation(self._client, settings)


class ClaudeConversation:
    def __init__(self, client: anthropic.Anthropic, settings: dict) -> None:
        self._client = client
        self._settings = settings
        self._messages: list[dict] = []

    def send(self, message: str | list[ToolResult]) -> Reply:
        content = message if isinstance(message, str) else [as_block(result) for result in message]
        self._messages.append({"role": "user", "content": content})
        try:
            response = self._client.beta.messages.create(messages=self._messages, **self._settings)
        # Short codes only: the full message may repeat parts of the request.
        except anthropic.AuthenticationError as exc:
            raise LlmError("llm_key_refused") from exc
        except anthropic.RateLimitError as exc:
            raise LlmError("llm_rate_limited") from exc
        except anthropic.APIStatusError as exc:
            raise LlmError(f"llm_http_{exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise LlmError("llm_unreachable") from exc

        # Unchanged, because Claude checks its own earlier thinking.
        self._messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "tool_use":
            calls = tuple(
                ToolCall(block.id, block.name, block.input)
                for block in response.content
                if block.type == "tool_use"
            )
            return Reply("", calls)
        # Anything else, such as a refusal or a cut-off answer, may hold half a tool call.
        if response.stop_reason != "end_turn":
            raise LlmError(f"llm_stopped_{response.stop_reason}"[:64])
        texts = [block.text for block in response.content if block.type == "text"]
        return Reply(texts[-1] if texts else "")


def as_block(result: ToolResult) -> dict:
    return {
        "type": "tool_result",
        "tool_use_id": result.call_id,
        "content": result.content,
        "is_error": result.is_error,
    }
