import types

from hans.core import mcp_client, shell, tools


def fake_mcp_tool(name='status', description='Show status'):
  return types.SimpleNamespace(name=name, description=description, input_schema={ 'type': 'object' })


def test_tool_schemas_list_builtin_then_mcp_tools(monkeypatch):
  monkeypatch.setattr(mcp_client, 'tools', [('git', fake_mcp_tool())])
  names = [t['function']['name'] for t in tools.tool_schemas()]
  assert names == [shell.SHELL_TOOL_FUNCTION, 'git__status']


def test_tool_catalog_lists_server_and_name(monkeypatch):
  monkeypatch.setattr(mcp_client, 'tools', [('git', fake_mcp_tool())])
  assert [(t['server'], t['name']) for t in tools.tool_catalog()] == [('hans', 'run_shell'), ('git', 'status')]


def test_run_tool_calls_mcp_server_after_approval(monkeypatch, answers):
  calls = []
  async def fake_call(server_cfg, name, args):
    calls.append((server_cfg, name, args))
    return { 'result': 'ok' }
  monkeypatch.setattr(mcp_client, 'server_config', { 'git': { 'command': 'git-mcp' } })
  monkeypatch.setattr(mcp_client, 'call_mcp_tool', fake_call)
  answers('y')
  assert tools.run_tool('git__status', { 'x': 1 }) == { 'result': 'ok' }
  assert calls == [({ 'command': 'git-mcp' }, 'status', { 'x': 1 })]


def test_run_tool_denied_does_not_call_server(monkeypatch, answers):
  async def fake_call(*args):
    raise AssertionError('should not be called')
  monkeypatch.setattr(mcp_client, 'call_mcp_tool', fake_call)
  answers('n')
  assert 'denied' in tools.run_tool('git__status', {})['error']


def test_run_tool_reports_server_failure(monkeypatch, answers):
  async def fake_call(*args):
    raise RuntimeError('boom')
  monkeypatch.setattr(mcp_client, 'server_config', { 'git': {} })
  monkeypatch.setattr(mcp_client, 'call_mcp_tool', fake_call)
  answers('y')
  assert tools.run_tool('git__status', {}) == { 'error': 'boom' }


def test_shell_tool_is_dispatched_to_shell(monkeypatch):
  monkeypatch.setattr(shell, 'run_shell_tool', lambda args: { 'got': args })
  assert tools.run_tool('hans__run_shell', { 'command': 'ls' }) == { 'got': { 'command': 'ls' } }
