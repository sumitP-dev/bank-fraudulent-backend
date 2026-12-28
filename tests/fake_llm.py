"""An LLM that follows a script and remembers everything it was sent."""

import json

from app.agent.llm import LlmError, Reply, ToolCall


def report(evidence, summary="It looks like fraud.", recommendation="BLOCK", timeline=None):
    timeline = timeline or [{"evidence_id": evidence[0], "description": "Something happened"}]
    return Reply(
        json.dumps(
            {
                "summary": summary,
                "timeline": timeline,
                "evidence_ids": evidence,
                "recommendation": recommendation,
            }
        )
    )


def call(name, **arguments):
    return Reply("", (ToolCall(f"call_{name}", name, arguments),))


class FakeLlm:
    """Each step is a Reply, an exception, or a function of the results it got so far."""

    model = "fake"

    def __init__(self, *steps):
        self.steps = steps
        self.sent = []

    def start(self, system, tools, report_schema):
        self.system, self.remaining = system, list(self.steps)
        return self

    def send(self, message):
        self.sent.append(message)
        if not self.remaining:
            raise LlmError("script_ended")
        step = self.remaining.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, Reply) else step(self)

    @property
    def results(self):
        """The successful tool results, parsed."""
        return [
            json.loads(result.content)
            for message in self.sent
            if isinstance(message, list)
            for result in message
            if not result.is_error
        ]

    @property
    def everything(self):
        return self.system + str(self.sent)
