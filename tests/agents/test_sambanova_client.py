"""SambaNova backend: request shape, JSON parsing, 400 fallback, retries (fake HTTP transport, no network)."""
import json

import httpx
import pytest

from transfer_agent.agents.llm.claude_client import create_client
from transfer_agent.agents.llm.claude_options import ClaudeOptions
from transfer_agent.agents.llm.sambanova_client import SambaNovaClient, extract_json

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}


def client(handler, **kw):
    opts = ClaudeOptions(api_key="k", backend="sambanova", model="gpt-oss-120b", max_retries=2, **kw)
    http = httpx.Client(base_url="https://api.sambanova.ai/v1", headers={"Authorization": "Bearer k"}, transport=httpx.MockTransport(handler))
    return SambaNovaClient(opts, http)


def reply(content, finish="stop"):
    return {"model": "gpt-oss-120b", "choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4, "prompt_tokens_details": {"cached_tokens": 3}}}


def test_extract_json_variants():
    assert extract_json('{"a":1}') == {"a": 1}
    assert extract_json('```json\n{"a":1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": {"b": 2}} done') == {"a": {"b": 2}}
    assert extract_json("no json") is None


def test_call_tool_sends_schema_and_parses():
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json=reply('{"x": 7}'))

    r = client(h).call_tool(system="S", user="U", tool_name="t", tool_description="D", schema=SCHEMA)
    assert r.data == {"x": 7} and (r.input_tokens, r.output_tokens, r.cached_tokens) == (10, 4, 3)
    b = seen["body"]
    assert seen["auth"] == "Bearer k" and b["model"] == "gpt-oss-120b" and b["response_format"]["type"] == "json_schema"
    assert b["messages"][1] == {"role": "user", "content": "U"} and '"x"' in b["messages"][0]["content"]


def test_400_falls_back_to_json_mode():
    calls = []

    def h(req):
        body = json.loads(req.content)
        calls.append(body.get("response_format", {}).get("type"))
        return httpx.Response(400, text="bad") if len(calls) == 1 else httpx.Response(200, json=reply('{"x": 1}'))

    assert client(h).call_tool(system="S", user="U", tool_name="t", tool_description="D", schema=SCHEMA).data == {"x": 1}
    assert calls == ["json_schema", "json_object"]


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    n = {"c": 0}

    def h(req):
        n["c"] += 1
        return httpx.Response(429, text="slow") if n["c"] < 3 else httpx.Response(200, json=reply("OK"))

    assert client(h).call_text(user="hi").text == "OK" and n["c"] == 3


def test_truncated_and_empty_raise():
    with pytest.raises(RuntimeError, match="cut off"):
        client(lambda r: httpx.Response(200, json=reply('{"x":', "length"))).call_tool(system="S", user="U", tool_name="t", tool_description="D", schema=SCHEMA)
    with pytest.raises(RuntimeError, match="no data"):
        client(lambda r: httpx.Response(200, json=reply("nothing"))).call_tool(system="S", user="U", tool_name="t", tool_description="D", schema=SCHEMA)


def test_factory_and_claude_model_name_fallback():
    c = create_client(ClaudeOptions(api_key="k", backend="sambanova"))
    assert isinstance(c, SambaNovaClient) and c.model == "gpt-oss-120b"
    with pytest.raises(ValueError):
        create_client(ClaudeOptions(backend="sambanova"))
