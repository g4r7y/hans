import json
from pydantic_monty import Monty, CollectString, MontyError
from hans.core import tools
from hans.core.ui import DK_GREY, COL_END

SEARCH_TOOL = {
  'type': 'function',
  'function': {
    'name': 'search',
    'description': "Find available tools."
                   "Runs Python code that filters the list variable `tools`, and returns the last expression and anything printed. "
                   "Each item of `tools` is a dict with keys 'server', 'name', 'description' and 'input_schema' (a JSON schema). "
                   "Example: [t['name'] for t in tools if t['server'] == 'git']. "
                   "Use to get tools and their args before calling execute_code. "
                   "Keep output small by returning only the fields you need.",
    'parameters': {
      'type': 'object',
      'properties': { 'code': { 'type': 'string', 'description': 'Python code that filters `tools`.' } },
      'required': ['code']
    }
  }
}

EXECUTE_CODE_TOOL = {
  'type': 'function',
  'function': {
    'name': 'execute_code',
    'description': "Run Python code in a sandbox to do work using tools. The function `call_tool(server, tool, args)` calls a tool and returns its result as a dict, "
                   "or a dict with an 'error' key if the call failed or the user denied it. Use print() for output; the last expression is returned as the result. "
                   "Chain several tool calls in one script and process results in code, so that only the final answer is returned. "
                   "Only a subset of Python is available: no third-party libraries, no file or network access except through call_tool.",
    'parameters': {
      'type': 'object',
      'properties': { 'code': { 'type': 'string', 'description': 'Python code to run.' } },
      'required': ['code']
    }
  }
}

# in code mode the LLM is given only these tools
CODEMODE_TOOLS = [SEARCH_TOOL, EXECUTE_CODE_TOOL]
CODEMODE_TOOL_NAMES = {'search', 'execute_code'}

CODEMODE_OUTPUT_LIMIT = 20000
CODEMODE_LIMITS = { 'max_feed_duration_secs': 10, 'max_memory': 256 * 1024 * 1024 }

def _truncate(text: str) -> str:
  if len(text) <= CODEMODE_OUTPUT_LIMIT:
    return text
  return text[:CODEMODE_OUTPUT_LIMIT] + f'\n... [truncated, {len(text) - CODEMODE_OUTPUT_LIMIT} more characters. Narrow the output.]'

def run_in_monty(code: str, inputs: dict, external_functions: dict) -> dict:
  """Run Python code in the Monty sandbox, which can only reach the host through the given functions.
  If successful, returns the result of the last expression and the printed stdout.
  If error, returns an error the model can use to correct its code and the printed stdout."""
  stdout = CollectString()
  try:
    with Monty() as pool:
      with pool.checkout(limits=CODEMODE_LIMITS) as session:
        value = session.feed_run(code, inputs=inputs, external_lookup=external_functions, print_callback=stdout)
  except MontyError as err:
    result = { 'error': f'{type(err).__name__}: {err}' }
    if stdout.output:
      result['stdout'] = _truncate(stdout.output)
    return result
  except Exception as err:
    return { 'error': f'Sandbox failure: {err}' }
  result = {}
  if stdout.output:
    result['stdout'] = _truncate(stdout.output)
  if value is not None:
    text = json.dumps(value, default=repr, ensure_ascii=False)
    result['result'] = json.loads(text) if len(text) <= CODEMODE_OUTPUT_LIMIT else _truncate(text)
  return result

def _call_tool_from_sandbox(server: str, tool: str, args: dict | None = None) -> dict:
  """The call_tool function exposed to sandboxed code. Each call goes through run_tool, so the user approves it as usual."""
  if not isinstance(args, (dict, type(None))):
    raise TypeError('args must be a dict')
  if not any(t['server'] == server and t['name'] == tool for t in tools.tool_catalog()):
    raise ValueError(f"unknown tool '{tool}' on server '{server}'. Use the search tool to find available tools.")
  name = f'{server}__{tool}'
  print(f'{DK_GREY}=> Sandbox calling tool: {server} {tool} {args or {}}{COL_END}')
  return tools.run_tool(name, args or {})

def run_codemode_tool(name: str, args: dict) -> tuple[dict, bool]:
  """Run the search or execute_code tool. Returns the result, and whether the call itself was malformed."""
  code = args.get('code')
  if not isinstance(code, str) or not code.strip():
    return { 'error': "Missing required argument 'code': a non-empty string of Python code." }, True
  if name == 'search':
    print(f'{DK_GREY}Searching tools{COL_END}')
    return run_in_monty(code, { 'tools': tools.tool_catalog() }, {}), False
  code_block = "\n".join("| " + line for line in code.splitlines())
  print(f'{DK_GREY}Running code in sandbox:\n{code_block}{COL_END}')
  return run_in_monty(code, {}, { 'call_tool': _call_tool_from_sandbox }), False

CODEMODE_RECORD_LIMIT = 2000

def codemode_record(messages: list[dict]) -> str:
  """Create a record containing the code that was run successfully, so the model can know what it did in earlier turns."""

  # collect results for each tool call
  results = {}
  for m in messages:
    if m.get('role') == 'tool':
      try:
        results[m.get('tool_call_id')] = json.loads(m.get('content') or '{}')
      except json.JSONDecodeError:
        results[m.get('tool_call_id')] = {}

  # collect the executed code blocks from all the tool results 
  blocks = []
  for m in messages:
    for tc in m.get('tool_calls') or []:
      if tc['function']['name'] != 'execute_code':
        continue
      result = results.get(tc.get('id'))
      if not isinstance(result, dict) or 'error' in result:
        continue
      try:
        code = json.loads(tc['function'].get('arguments') or '{}').get('code') or ''
      except (json.JSONDecodeError, AttributeError):
        continue
      if len(code) > CODEMODE_RECORD_LIMIT:
        code = code[:CODEMODE_RECORD_LIMIT] + '\n# ... [truncated]'
      blocks.append(f'```python\n{code}\n```')
  if not blocks:
    return ''
  return '[Code run with execute_code for this answer (outputs not kept):]\n' + '\n'.join(blocks) + '\n\n'
