import pytest

import hans
from core.usage import new_usage, sum_usage


def test_sum_usage_adds_each_counter():
  a, b = new_usage(), new_usage()
  a['prompt'], a['total'] = 10, 12
  b['prompt'], b['requests'] = 5, 1
  total = sum_usage([a, b])
  assert (total['prompt'], total['total'], total['requests']) == (15, 12, 1)


def test_parse_usage_openai_style():
  parsed = hans.parse_usage({ 'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15,
                         'prompt_tokens_details': { 'cached_tokens': 4 }, 'completion_tokens_details': { 'reasoning_tokens': 2 } })
  assert parsed == { 'prompt': 10, 'completion': 5, 'total': 15, 'cached': 4, 'reasoning': 2 }


def test_parse_usage_alternative_names_and_missing_total():
  assert hans.parse_usage({ 'input_tokens': 7, 'output_tokens': 3 }) == { 'prompt': 7, 'completion': 3, 'total': 10, 'cached': 0, 'reasoning': 0 }


@pytest.mark.parametrize('value', [None, 'x', [], 0])
def test_parse_usage_without_usage_object(value):
  assert hans.parse_usage(value) is None
