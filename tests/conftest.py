import builtins
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hans.core import config, mcp_client, permissions, providers, shell, state


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
  """Run each test with its own working dir and settings file, and no leftover permissions, tools or shell history."""
  work = tmp_path / 'work'
  work.mkdir()
  monkeypatch.setattr(state, 'working_dir', str(work.resolve()))
  monkeypatch.setattr(state, 'codemode', False)
  monkeypatch.setattr(config, 'APP_DIR', str(tmp_path))
  monkeypatch.setattr(mcp_client, 'tools', [])
  monkeypatch.setattr(mcp_client, 'server_config', {})
  monkeypatch.setattr(providers, 'providers_config', {})
  monkeypatch.setattr(providers, 'default_model_ref', None)
  monkeypatch.setattr(providers, 'compaction_model_ref', None)
  permissions.allowed_tools.clear()
  permissions.denied_tools.clear()
  shell.shell_runs.clear()
  yield
  permissions.allowed_tools.clear()
  permissions.denied_tools.clear()
  shell.shell_runs.clear()


@pytest.fixture
def settings_file(tmp_path):
  return tmp_path / 'settings.json'


@pytest.fixture
def answers(monkeypatch):
  """Script the replies to input() prompts. Returns the list of prompts that were shown."""
  def script(*replies):
    remaining = list(replies)
    prompts = []
    def fake_input(prompt=''):
      prompts.append(prompt)
      if not remaining:
        raise AssertionError(f'unexpected prompt: {prompt!r}')
      return remaining.pop(0)
    monkeypatch.setattr(builtins, 'input', fake_input)
    return prompts
  return script
