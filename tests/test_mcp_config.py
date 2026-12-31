import json

from hans.core import mcp_client, state


def test_cwd_placeholder_is_replaced_in_server_config():
  resolved = mcp_client._resolve_mcp_config({ 'command': 'run', 'args': ['--root', '${cwd}'], 'env': { 'DIR': '${cwd}/x' } })
  assert resolved['args'] == ['--root', state.working_dir]
  assert resolved['env'] == { 'DIR': f'{state.working_dir}/x' }


def test_load_mcp_config_keeps_valid_servers_and_rejects_reserved_name(tmp_path, capsys):
  servers = { 'good': { 'command': 'x' }, 'hans': { 'command': 'y' }, 'bad': {} }
  (tmp_path / 'mcp.json').write_text(json.dumps({ 'mcpServers': servers }))
  mcp_client.load_mcp_config()
  assert list(mcp_client.server_config) == ['good']
  assert 'reserved' in capsys.readouterr().out


def test_load_mcp_config_without_file_means_no_servers():
  mcp_client.load_mcp_config()
  assert mcp_client.server_config == {}
