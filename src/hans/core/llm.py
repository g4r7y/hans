import json
import requests
from requests.models import HTTPError
from hans.core.ui import STOP_CHAR, RED, COL_END


def as_text(value) -> str | None:
  """Helper to return value as a string.

  Response token may have been co-erced to a non-string when serialised,
  so, if necessary, this reverses that to ensure it is a string.
  """
  if value is None or isinstance(value, str):
    return value
  return json.dumps(value)

def _to_int(value) -> int:
  try:
    return int(value or 0)
  except (TypeError, ValueError):
    return 0

def parse_usage(u: dict | None) -> dict | None:
  """Build a usage object from an OpenAI-compatible response (or None if there isn't one)."""
  if not isinstance(u, dict):
    return None
  prompt = _to_int(u.get('prompt_tokens', u.get('input_tokens')))
  completion = _to_int(u.get('completion_tokens', u.get('output_tokens')))
  prompt_details = u.get('prompt_tokens_details') or u.get('input_tokens_details') or {}
  completion_details = u.get('completion_tokens_details') or u.get('output_tokens_details') or {}

  reasoning = _to_int(
     completion_details.get('reasoning_tokens') or completion_details.get('thinking_tokens')
   )

  return {
    'prompt': prompt,
    'completion': completion,
    'total': _to_int(u.get('total_tokens')) or prompt + completion,
    'cached': _to_int(prompt_details.get('cached_tokens')) if isinstance(prompt_details, dict) else 0,
    'reasoning': reasoning
  }

def raise_for_bad_response(response):
  if not response.ok:
    try:
        # Try to parse JSON error details
        err_info = response.json()
        err_msg = err_info.get('error') or err_info.get('message') or response.text
    except Exception:
        err_msg = response.text
    raise HTTPError(f'{response.status_code}: {err_msg}')

def synchronous_llm_request(creds: dict[str, str], model: str, payload: dict[str, str]):
  """Send a request to cloudflare workers AI and wait for complete reponse (only used for images)."""
  urlTemplate = 'https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{cf_model}'
  url = urlTemplate.format(account=creds['account'], cf_model=model)
  hdrs = {'Authorization': 'Bearer '+ creds['token']}

  try:
    response = requests.post(url, headers=hdrs, data=json.dumps(payload))
    raise_for_bad_response(response)
  except Exception as err:
    print(f'{RED}Error: {err}{COL_END}')
    return ''

  result = response.json().get('result')
  if result is None:
    print('Unexpected response from Workers AI:\n', response.json())
    return ''

  answer = as_text(result.get('description'))
  if answer is None:
    print(f'Failed to parse {model} response:', result)
    answer = ''

  return answer

def streaming_llm_request(model: dict, payload: dict, on_text, on_reasoning):
  """Send a request to the model's OpenAI-compatible chat completions endpoint and receive server-sent event (SSE) 
  stream with incremental response. Response deltas are passed to callbacks for rendering as they come in.
  """
  on_text = on_text or (lambda _: None)
  on_reasoning = on_reasoning or (lambda _: None)
  url = model['url']
  hdrs = { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' }
  if model['api_key']:
    hdrs['Authorization'] = 'Bearer ' + model['api_key']
  payload = { **payload, 'model': model['id'], 'stream': True }
  if model.get('stream_usage', True):
    # without this, OpenAI-style servers don't report token usage in the stream
    payload['stream_options'] = { 'include_usage': True }

  answer = ''
  reasoning = ''
  # the key used in the model api for reasoning, use this as default but we'll change it if model uses something different
  reasoning_key = 'reasoning_content'
  finish_reason = None
  # tool call fragments, keyed by their index in the response, accumulated across chunks
  tool_frags: dict[int, dict] = {}
  complete = False
  # providers may repeat running totals, so keep only the last usage object seen
  raw_usage = None

  try:
    with requests.post(url, headers=hdrs, data=json.dumps(payload), stream=True, timeout=(10, 300)) as response:
      raise_for_bad_response(response)
      response.encoding = 'utf-8'
      for line in response.iter_lines(decode_unicode=True):
        # blank lines separate events, and ':' lines are keep-alive comments
        if not line or line.startswith(':') or not line.startswith('data:'):
          continue
        data = line[len('data:'):].strip()
        if data == '[DONE]':
          complete = True
          break
        try:
          chunk = json.loads(data)
        except json.JSONDecodeError:
          print(f'Invalid JSON response: {data}')
          continue

        if chunk.get('usage'):
          raw_usage = chunk['usage']
          
        choices = chunk.get('choices') or []
        if not choices:
          # final usage-only chunk
          continue
        choice = choices[0]
        delta = choice.get('delta') or {}

        text = as_text(delta.get('content')) or ''
        if text:
          answer += text
          on_text(text)

        # some models have 'reasoning', others have 'reasoning_content', claude has 'reasoning_text'
        for key in ('reasoning_content', 'reasoning', 'reasoning_text'):
          thinking = as_text(delta.get(key)) or ''
          if thinking:
            # remember which key this model uses, so we can echo it back when making tool calls
            reasoning_key = key
            reasoning += thinking
            on_reasoning(thinking)
            break

        for tc in delta.get('tool_calls') or []:
          index = tc.get('index')
          if index is None:
            index = max(tool_frags) if tool_frags else 0
          if index not in tool_frags:
            # create new tool frag
            tool_frags[index] = { 'id': None, 'name': None, 'arguments': '' }
          frag = tool_frags[index]  
          # populate tool frag from tool_call chunk
          if tc.get('id'):
            frag['id'] = tc['id']
          function = tc.get('function') or {}
          if function.get('name'):
            frag['name'] = function['name']
          # arguments arrive as partial JSON string fragments
          frag['arguments'] += function.get('arguments') or ''

        if choice.get('finish_reason'):
          finish_reason = choice['finish_reason']
  except Exception as err:
    print(f'\n{RED}Error: {err}{COL_END}')
    return None

  if not complete:
    # the stream should always end with a [DONE] sentinel, so this means it was cut short
    print(f'\n{RED}Response stream ended unexpectedly.{COL_END}')

  tool_calls = [
    {
      'id': frag['id'] or f'call_{index}',
      'type': 'function',
      'function': { 'name': frag['name'], 'arguments': frag['arguments'] or '{}' }
    }
    for index, frag in sorted(tool_frags.items()) if frag['name']
  ]

  if model['stop_char']:
    # our system prompt asks to append special stop char, so if it's not there then response is (probably) truncated
    truncated = STOP_CHAR not in answer[-10:] and len(answer) > 800
    # strip the stop char from the answer
    answer = answer.rstrip().removesuffix(STOP_CHAR).rstrip()
  else:
    # model should report truncation as either 'model_length' or 'length'
    truncated = finish_reason in ('length', 'model_length')

  return answer, reasoning, reasoning_key, truncated, tool_calls, parse_usage(raw_usage)

def prompt_llm(model: dict, messages: list[dict[str, str]], tools: list[dict] | None = None, on_text=None, on_reasoning=None):
  """Send messages to the model. `tools` is the OpenAI function list to offer, sent only if the model supports tool calling."""
  payload = { 
    'messages': messages,
    'max_tokens': model['max_tokens']
  }

  if model['tools'] and tools:
    payload['tools'] = tools

  # merge any per-model extra parameters (e.g. reasoning_effort) from providers.json
  payload.update(model.get('extra_params') or {})

  # assume all our models support streaming
  result = streaming_llm_request(model, payload, on_text, on_reasoning)
  if result is None:
    return '','','reasoning_content',False,[],None
  return result
