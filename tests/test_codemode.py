import json

from hans.core import codemode


def test_run_in_monty_returns_result_and_stdout():
  result = codemode.run_in_monty('print("hi")\n1 + 2', {}, {})
  assert result == { 'stdout': 'hi\n', 'result': 3 }


def test_run_in_monty_reports_errors_with_stdout():
  result = codemode.run_in_monty('print("before")\n1 / 0', {}, {})
  assert 'ZeroDivisionError' in result['error']
  assert result['stdout'] == 'before\n'


def test_sandbox_has_no_host_access():
  assert 'PermissionError' in codemode.run_in_monty("open('/etc/passwd').read()", {}, {})['error']
  assert 'subprocess' in codemode.run_in_monty('import subprocess', {}, {})['error']


def test_search_sees_builtin_shell_tool():
  result, malformed = codemode.run_codemode_tool('search', { 'code': '[t["server"] + "." + t["name"] for t in tools]' })
  assert not malformed
  assert result['result'] == ['hans.run_shell']


def test_execute_code_calls_shell_tool_through_call_tool(answers):
  answers('y')
  code = "call_tool('hans', 'run_shell', {'command': 'echo hi'})['stdout']"
  result, malformed = codemode.run_codemode_tool('execute_code', { 'code': code })
  assert not malformed
  assert result['result'] == 'hi\n'


def test_call_tool_rejects_unknown_tool():
  result, _ = codemode.run_codemode_tool('execute_code', { 'code': "call_tool('nope', 'x', {})" })
  assert 'unknown tool' in result['error']


def test_missing_code_is_malformed():
  assert codemode.run_codemode_tool('execute_code', {})[1] is True


def execute_code_messages(code, result):
  call = { 'id': '1', 'type': 'function', 'function': { 'name': 'execute_code', 'arguments': json.dumps({ 'code': code }) } }
  return [{ 'role': 'assistant', 'content': '', 'tool_calls': [call] },
          { 'role': 'tool', 'tool_call_id': '1', 'name': 'execute_code', 'content': json.dumps(result) }]


def test_codemode_record_keeps_successful_code():
  note = codemode.codemode_record(execute_code_messages('x = 1', { 'result': 1 }))
  assert 'x = 1' in note and note.startswith('[Code run with execute_code')


def test_codemode_record_skips_failed_code():
  assert codemode.codemode_record(execute_code_messages('x = 1', { 'error': 'boom' })) == ''
