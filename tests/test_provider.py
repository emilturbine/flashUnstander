import asyncio
from types import SimpleNamespace as NS

import pytest

from flashunstander.provider import stream_response, supports_images, supports_search


class FakeStream:
    def __init__(self, events):
        self.events = events
        self.closed = False

    def __aiter__(self):
        async def iterate():
            for event in self.events:
                yield event
        return iterate()

    async def close(self):
        self.closed = True


def test_deepseek_image_stream_and_usage():
    async def scenario():
        stream = FakeStream([
            NS(usage=None, choices=[NS(delta=NS(content="hi"), finish_reason=None)]),
            NS(usage=None, choices=[NS(delta=NS(content=None), finish_reason="stop")]),
            NS(usage=NS(prompt_tokens=12, completion_tokens=2), choices=[]),
        ])
        args = {}
        async def create(**kwargs):
            args.update(kwargs)
            return stream
        client = NS(chat=NS(completions=NS(create=create)))
        events = [event async for event in stream_response(client, "deepseek", "deepseek-flash",
                  [{"role": "user", "content": "describe"}], 100, ["data:image/png;base64,AA=="])]
        assert events[0].text == "hi"
        assert events[-1].input_tokens == 12
        assert args["messages"][0]["content"][1]["type"] == "image_url"
        assert args["extra_body"] == {"thinking": {"type": "disabled"}}
        assert stream.closed
    asyncio.run(scenario())


def test_deepseek_thinking_web_search_and_length():
    async def scenario():
        assert supports_search("deepseek", "deepseek-flash")
        assert not supports_search("deepseek", "deepseek-v4-pro")
        search_call = {"action": {"type": "search", "queries": ["a query"]}}
        finished_call = dict(search_call, status="completed", sources=[{"title": "a source"}])
        stream = FakeStream([
            NS(usage=None, choices=[NS(delta=NS(reasoning_content="think"), finish_reason=None)]),
            NS(usage=None, choices=[NS(delta=NS(), finish_reason=None,
                                       server_tool_event={"type": "call_started", "call": search_call})]),
            NS(usage=None, choices=[NS(delta=NS(), finish_reason=None,
                                       server_tool_event={"type": "call_completed", "call": finished_call})]),
            NS(usage=None, choices=[NS(delta=NS(content="partial text"), finish_reason="length")]),
            NS(usage=NS(prompt_tokens=12, completion_tokens=20), choices=[]),
        ])
        arguments = {}

        async def create(**kwargs):
            arguments.update(kwargs)
            return stream

        client = NS(chat=NS(completions=NS(create=create)))
        messages = [{"role": "user", "content": "look it up"}]
        events = [event async for event in stream_response(
            client, "deepseek", "deepseek-flash", messages, 20, thinking=True, search=True,
        )]
        assert arguments["extra_body"] == {
            "thinking": {"type": "enabled"},
            "tools": [{"type": "deepseek_web_search"}],
        }
        assert [event.kind for event in events] == ["reasoning", "search", "search", "text", "truncated"]
        assert "a query" in events[1].text and "a source" in events[2].text
        assert events[3].text == "partial text"
        assert events[4].input_tokens == 12 and events[4].output_tokens == 20
        assert stream.closed

    asyncio.run(scenario())


def test_image_model_rejection():
    assert supports_images("deepseek", "deepseek-flash")
    assert not supports_images("deepseek", "deepseek-pro")
    async def scenario():
        with pytest.raises(ValueError):
            _ = [event async for event in stream_response(None, "deepseek", "deepseek-pro",
                 [{"role": "user", "content": "describe"}], 100, ["https://example.com/a.png"])]
    asyncio.run(scenario())


@pytest.mark.parametrize("protocol", ["chat", "responses"])
def test_custom_provider_routes_stream_by_protocol(protocol):
    from unittest.mock import AsyncMock

    messages = [{"role": "user", "content": "hi"}]
    if protocol == "chat":
        stream = FakeStream([
            NS(choices=[NS(delta=NS(content="ok"), finish_reason="stop")]),
            NS(choices=[], usage=NS(prompt_tokens=6, completion_tokens=2)),
        ])
        create = AsyncMock(return_value=stream)
        client = NS(chat=NS(completions=NS(create=create)))
    else:
        stream = FakeStream([
            NS(type="response.output_text.delta", delta="ok"),
            NS(type="response.completed", response=NS(usage=NS(input_tokens=6, output_tokens=2))),
        ])
        create = AsyncMock(return_value=stream)
        client = NS(responses=NS(create=create))

    async def consume():
        return [event async for event in stream_response(
            client, "my-gateway", "custom-model", messages, 100, protocol=protocol)]

    events = asyncio.run(consume())
    assert events[0].text == "ok"
    assert (events[-1].kind, events[-1].input_tokens, events[-1].output_tokens) == ("completed", 6, 2)
    arguments = create.await_args.kwargs
    assert arguments["model"] == "custom-model"
    if protocol == "chat":
        assert arguments["messages"] == messages
        assert "extra_body" not in arguments and "stream_options" not in arguments
    else:
        assert arguments["input"] == messages and arguments["store"] is False
    assert stream.closed
