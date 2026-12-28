"""The Claude adapter against a fake network. Nothing leaves this computer."""

import json

import httpx2
import pytest
from anthropic import DefaultHttpxClient

from app.agent.claude import Claude
from app.agent.llm import LlmError, ToolResult
from app.agent.report import RawReport
from app.agent.tools import TOOLS

KEY = "sk-test-not-a-real-key"
THINKING = {"type": "thinking", "thinking": "", "signature": "signed"}
TOOL_USE = {"type": "tool_use", "id": "toolu_1", "name": "get_alert", "input": {}}


def answer(stop_reason, *content):
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "m",
            "content": list(content),
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    )


def talk(*responses, model="claude-opus-5-6"):
    requests, queue = [], list(responses)

    def handle(request):
        requests.append(json.loads(request.content))
        response = queue.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    client = DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    llm = Claude(KEY, model, http_client=client, max_retries=0)
    return llm.start("Be careful.", TOOLS, RawReport.model_json_schema()), requests


def test_tool_calls_and_the_report():
    chat, requests = talk(
        answer("tool_use", THINKING, TOOL_USE),
        answer("end_turn", {"type": "text", "text": "Done."}, {"type": "text", "text": "{}"}),
    )
    [call] = chat.send("Start").calls
    assert (call.id, call.name, call.arguments) == ("toolu_1", "get_alert", {})
    reply = chat.send([ToolResult("toolu_1", "facts", is_error=True)])
    assert (reply.text, reply.calls) == ("{}", ())

    first, second = requests
    assert first["system"] == "Be careful."
    assert [tool["name"] for tool in first["tools"]] == [tool.name for tool in TOOLS]
    for tool in first["tools"]:
        assert tool["strict"] and tool["input_schema"]["additionalProperties"] is False
        assert tool["input_schema"]["required"] == list(tool["input_schema"]["properties"])
    assert first["output_config"]["format"]["type"] == "json_schema"
    # The earlier turn goes back unchanged, thinking included.
    assert second["messages"][1]["content"][0] == THINKING
    assert second["messages"][2]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "facts", "is_error": True}
    ]


def test_the_fallback_is_only_sent_to_models_that_accept_it():
    for model, expected in (("claude-opus-5-6", "default"), ("claude-haiku-5-5", None)):
        chat, requests = talk(answer("end_turn"), model=model)
        assert chat.send("Start").text == ""
        assert requests[0].get("fallbacks") == expected


@pytest.mark.parametrize("reason", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_an_unfinished_answer_never_runs_a_tool(reason):
    chat, _ = talk(answer(reason, TOOL_USE))
    with pytest.raises(LlmError, match=f"llm_stopped_{reason}"):
        chat.send("Start")


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx2.Response(401, json={"error": {"message": KEY}}), "llm_key_refused"),
        (httpx2.Response(429, json={}), "llm_rate_limited"),
        (httpx2.Response(500, json={}), "llm_http_500"),
        (httpx2.ConnectError("down"), "llm_unreachable"),
        (httpx2.ReadTimeout("slow"), "llm_unreachable"),
    ],
)
def test_errors_become_short_codes(response, code):
    chat, _ = talk(response)
    with pytest.raises(LlmError) as error:
        chat.send("Start")
    assert str(error.value) == code
