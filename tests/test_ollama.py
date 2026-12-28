"""The Ollama adapter against a fake server on this computer."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import ValidationError

from app.agent.llm import LlmError, ToolResult
from app.agent.ollama import Ollama
from app.agent.report import RawReport
from app.agent.tools import TOOLS
from app.agent.worker import make_llm
from app.config import AgentSettings

SCHEMA = RawReport.model_json_schema()
CALL = {"function": {"name": "get_alert", "arguments": {}}}


def answer(done_reason="stop", **message):
    return 200, {"message": {"role": "assistant", **message}, "done_reason": done_reason}


@pytest.fixture
def server():
    requests, queue = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = queue.pop(0)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    http.requests, http.queue = requests, queue
    http.url = f"http://127.0.0.1:{http.server_port}"
    yield http
    http.shutdown()
    http.server_close()


def talk(server, *answers):
    server.queue += answers
    return Ollama(server.url, "some-model").start("Be careful.", TOOLS, SCHEMA)


def test_tool_calls_come_first_and_the_format_only_at_the_end(server):
    chat = talk(
        server,
        answer(content="", tool_calls=[CALL, CALL]),
        answer(content="I think it is fraud."),
        answer(content='{"a": 1}'),
        answer(content='{"a": 2}'),
    )
    first, second = chat.send("Start").calls
    assert first.name == second.name == "get_alert" and first.id != second.id
    reply = chat.send(
        [
            ToolResult(first.id, "event_1 device_2 user_3"),
            ToolResult(second.id, "no", is_error=True),
        ]
    )
    assert (reply.text, reply.calls) == ('{"a": 1}', ())
    assert chat.send("Wrong, again.").text == '{"a": 2}'

    look, draft, write, again = server.requests
    assert [tool["function"]["name"] for tool in look["tools"]] == [tool.name for tool in TOOLS]
    assert "format" not in look and "format" not in draft
    assert look["truncate"] is False
    assert [m["content"] for m in draft["messages"][-2:]] == [
        "event_1 device_2 user_3",
        "Error: no",
    ]
    assert write["format"] == again["format"]
    fields = write["format"]["properties"]
    assert fields["timeline"]["maxItems"] == 10
    # Only what the tools returned can be cited, and only an event has a moment.
    assert fields["evidence_ids"]["items"]["enum"] == ["device_2", "event_1"]
    assert write["format"]["$defs"]["Moment"]["properties"]["evidence_id"]["enum"] == ["event_1"]
    assert "enum" not in fields["summary"]
    assert write["messages"][-2]["content"] == "I think it is fraud."
    assert write["format"]["required"] == SCHEMA["required"]
    # The same beginning every time, so the model does not read it all again.
    assert look["tools"] == write["tools"] == again["tools"]
    assert again["messages"][-1]["content"] == "Wrong, again."


@pytest.mark.parametrize(
    ("response", "code"),
    [
        ((404, {"error": "secret"}), "llm_model_missing"),
        ((500, {"error": "secret"}), "llm_http_500"),
        ((200, b"not json"), "llm_unreachable"),
        (answer("length", tool_calls=[CALL]), "llm_stopped_length"),
    ],
)
def test_errors_become_short_codes(server, response, code):
    with pytest.raises(LlmError) as error:
        talk(server, response).send("Start")
    assert str(error.value) == code


def test_ollama_that_is_not_running():
    chat = Ollama("http://127.0.0.1:1", "some-model").start("Be careful.", TOOLS, SCHEMA)
    with pytest.raises(LlmError, match="llm_unreachable"):
        chat.send("Start")


def settings(**values):
    base = {
        "postgres_db": "test",
        "postgres_host": "postgres.invalid",
        "agent_read_db_password": "r",
        "agent_write_db_password": "w",
        "llm_model": "some-model",
    }
    return AgentSettings(_env_file=None, **base | values)


def test_the_provider_is_a_setting(monkeypatch):
    for name in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "OLLAMA_URL"):
        monkeypatch.delenv(name, raising=False)
    assert isinstance(make_llm(settings(llm_provider="ollama")), Ollama)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        make_llm(settings())
    assert make_llm(settings(anthropic_api_key="k")).model == "some-model"
    with pytest.raises(SystemExit, match="LLM_MODEL"):
        make_llm(settings(llm_provider="ollama", llm_model=""))
    with pytest.raises(ValidationError):
        settings(llm_provider="ollama", ollama_url="file:///etc/passwd")
