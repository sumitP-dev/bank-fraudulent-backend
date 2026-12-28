"""A free LLM that runs on this computer with Ollama. No key, and no data leaves the machine."""

import json
import re
import urllib.error
import urllib.request
from typing import Any

from app.agent.llm import Conversation, LlmError, Reply, ToolCall, ToolResult
from app.agent.tools import Tool

# A local model is slow, above all for its first answer, when it is loaded into memory.
TIMEOUT_SECONDS = 180.0
# Room for all tool results of one alert. More needs more memory.
CONTEXT_TOKENS = 16_384
MAX_ANSWER_TOKENS = 3_000
MAX_LIST = 10

NOW_WRITE = """\
Now write the final report as JSON.
- summary: 60 to 150 words in full sentences. The conclusion first, then the facts with their \
numbers and times, then what speaks against it. Never only one word.
- timeline: the 3 to 8 most important moments, each with one sentence that says what happened.
- evidence_ids: the records that support the recommendation.
- recommendation: BLOCK, RELEASE or CONTACT_CUSTOMER, following from the summary.\
"""
# Which records the model may cite where. Only events and transfers have an exact moment.
CITABLE = {
    "evidence_id": r"\b(?:event|transfer)_\d+\b",
    "evidence_ids": r"\b(?:event|transfer|device|beneficiary)_\d+\b",
}


class Ollama:
    def __init__(self, url: str, model: str, think: bool = False) -> None:
        self.model = model
        self._url = f"{url.rstrip('/')}/api/chat"
        self._think = think

    def start(self, system: str, tools: tuple[Tool, ...], report_schema: dict) -> Conversation:
        settings = {
            "model": self.model,
            "stream": False,
            "think": self._think,
            # An error is better than an investigation that silently forgot its first facts.
            "truncate": False,
            "shift": False,
            "options": {
                "num_ctx": CONTEXT_TOKENS,
                "num_predict": MAX_ANSWER_TOKENS,
                "temperature": 0,
            },
        }
        offered = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": {"required": [], **tool.input.model_json_schema()},
                },
            }
            for tool in tools
        ]
        return OllamaConversation(self._url, settings, system, offered, report_schema)


def for_small_models(schema: Any, facts: str, name: str = "") -> Any:
    """The same schema, but every list ends, and only records that the tools returned can be cited.

    Small models otherwise go on and on, or cite things that do not exist.
    """
    if isinstance(schema, list):
        return [for_small_models(item, facts) for item in schema]
    if not isinstance(schema, dict):
        return schema
    limited = {
        # The items of a list inherit its name.
        key: for_small_models(value, facts, name if key == "items" else key)
        for key, value in schema.items()
    }
    if schema.get("type") == "array":
        limited["maxItems"] = MAX_LIST
    if schema.get("type") == "string" and name in CITABLE:
        if known := sorted(set(re.findall(CITABLE[name], facts))):
            limited["enum"] = known
    return limited


class OllamaConversation:
    def __init__(
        self, url: str, settings: dict, system: str, tools: list[dict], schema: dict
    ) -> None:
        self._url = url
        self._settings = settings
        self._tools = tools
        self._schema = schema
        self._messages: list[dict] = [{"role": "system", "content": system}]
        self._names: dict[str, str] = {}
        self._writing = False

    def send(self, message: str | list[ToolResult]) -> Reply:
        if isinstance(message, str):
            self._messages.append({"role": "user", "content": message})
        else:
            self._messages += [self._as_message(result) for result in message]

        if not self._writing:
            answer = self._ask(tools=self._tools)
            if answer.get("tool_calls"):
                self._messages.append(answer)
                return Reply("", tuple(self._call(call) for call in answer["tool_calls"]))
            # It has seen enough. A fixed format would prevent tool calls, so it is only
            # demanded now. The free-form draft stays, as notes for the report.
            self._writing = True
            facts = " ".join(m["content"] for m in self._messages if m["role"] == "tool")
            self._schema = for_small_models(self._schema, facts)
            self._messages += [answer, {"role": "user", "content": NOW_WRITE}]
        # The tools stay, although the format rules out calling one: without them the prompt would
        # begin differently, and the model would have to read everything again.
        answer = self._ask(tools=self._tools, format=self._schema)
        self._messages.append(answer)
        return Reply(answer.get("content") or "")

    def _call(self, call: dict) -> ToolCall:
        # Ollama does not number its calls, but the investigator matches results by id.
        id_ = f"call_{len(self._names) + 1}"
        self._names[id_] = call["function"]["name"]
        return ToolCall(id_, self._names[id_], call["function"].get("arguments") or {})

    def _as_message(self, result: ToolResult) -> dict:
        content = f"Error: {result.content}" if result.is_error else result.content
        return {"role": "tool", "tool_name": self._names[result.call_id], "content": content}

    def _ask(self, **extra) -> dict:
        body = json.dumps({**self._settings, "messages": self._messages, **extra}).encode()
        request = urllib.request.Request(  # noqa: S310 - the address comes from our settings
            self._url, body, {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                answer = json.load(response)
            # Short codes only: the full message may repeat parts of the request.
        except urllib.error.HTTPError as exc:
            # 404 means that the model was not downloaded.
            code = "llm_model_missing" if exc.code == 404 else f"llm_http_{exc.code}"
            raise LlmError(code) from exc
        except (OSError, ValueError) as exc:
            raise LlmError("llm_unreachable") from exc
        # "length" is a cut-off answer, which may hold half a tool call.
        if answer.get("done_reason") != "stop":
            raise LlmError(f"llm_stopped_{answer.get('done_reason')}"[:64])
        return answer["message"]
