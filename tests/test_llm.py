import json

import pytest

from hans.core import llm


def test_parse_usage_openai_style():
  parsed = llm.parse_usage({ 'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15,
                         'prompt_tokens_details': { 'cached_tokens': 4 }, 'completion_tokens_details': { 'reasoning_tokens': 2 } })
  assert parsed == { 'prompt': 10, 'completion': 5, 'total': 15, 'cached': 4, 'reasoning': 2 }


def test_parse_usage_alternative_names_and_missing_total():
  assert llm.parse_usage({ 'input_tokens': 7, 'output_tokens': 3 }) == { 'prompt': 7, 'completion': 3, 'total': 10, 'cached': 0, 'reasoning': 0 }


@pytest.mark.parametrize('value', [None, 'x', [], 0])
def test_parse_usage_without_usage_object(value):
  assert llm.parse_usage(value) is None


class FakeResponse:
  ok = True

  def __init__(self, lines):
    self.lines = lines

  def __enter__(self):
    return self

  def __exit__(self, *exc):
    return False

  def iter_lines(self, decode_unicode=True):
    return iter(self.lines)


MODEL = { 'url': 'http://x/chat/completions', 'api_key': 'k', 'id': 'm', 'stop_char': False, 'tools': True, 'max_tokens': 10 }


def fake_post(monkeypatch, lines, sent):
  def post(url, headers, data, **kwargs):
    sent.append(json.loads(data))
    return FakeResponse(lines)
  monkeypatch.setattr(llm.requests, 'post', post)


def test_streaming_request_assembles_text_reasoning_tool_calls_and_usage(monkeypatch):
  chunks = [
    { 'choices': [{ 'delta': { 'reasoning': 'hm' } }] },
    { 'choices': [{ 'delta': { 'content': 'Hel' } }] },
    { 'choices': [{ 'delta': { 'content': 'lo', 'tool_calls': [{ 'index': 0, 'id': 'c1', 'function': { 'name': 't', 'arguments': '{"a"' } }] } }] },
    { 'choices': [{ 'delta': { 'tool_calls': [{ 'index': 0, 'function': { 'arguments': ': 1}' } }] }, 'finish_reason': 'tool_calls' }] },
    { 'choices': [], 'usage': { 'prompt_tokens': 3, 'completion_tokens': 2 } },
  ]
  sent, seen = [], []
  fake_post(monkeypatch, ['data: ' + json.dumps(c) for c in chunks] + ['', ': keep-alive', 'data: [DONE]'], sent)
  answer, reasoning, key, truncated, tool_calls, usage = llm.streaming_llm_request(MODEL, { 'messages': [] }, seen.append, None)
  assert (answer, reasoning, key, truncated) == ('Hello', 'hm', 'reasoning', False)
  assert tool_calls == [{ 'id': 'c1', 'type': 'function', 'function': { 'name': 't', 'arguments': '{"a": 1}' } }]
  assert usage['total'] == 5 and seen == ['Hel', 'lo']
  assert sent[0]['stream'] is True and sent[0]['model'] == 'm'


def test_prompt_llm_only_offers_tools_to_models_that_support_them(monkeypatch):
  sent = []
  fake_post(monkeypatch, ['data: [DONE]'], sent)
  tools = [{ 'type': 'function', 'function': { 'name': 't' } }]
  llm.prompt_llm(MODEL, [], tools)
  llm.prompt_llm({ **MODEL, 'tools': False }, [], tools)
  llm.prompt_llm(MODEL, [], None)
  assert [('tools' in p) for p in sent] == [True, False, False]
