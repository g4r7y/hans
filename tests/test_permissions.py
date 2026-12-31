import json

from hans.core import permissions


def test_permissions_round_trip_through_settings_file(settings_file):
  settings_file.write_text(json.dumps({ 'other': 1, 'permissions': { 'allow': ['a__x'], 'deny': ['b__y'] } }))
  permissions.load_permissions()
  assert permissions.allowed_tools == {'a__x'} and permissions.denied_tools == {'b__y'}
  permissions.allowed_tools.add('c__z')
  permissions.save_permissions()
  saved = json.loads(settings_file.read_text())
  assert saved['other'] == 1 and saved['permissions'] == { 'allow': ['a__x', 'c__z'], 'deny': ['b__y'] }


def test_invalid_settings_file_means_no_permissions_and_is_not_overwritten(settings_file, capsys):
  settings_file.write_text(json.dumps({ 'permissions': { 'allow': 'nope' } }))
  permissions.load_permissions()
  assert permissions.allowed_tools == set()
  assert 'invalid' in capsys.readouterr().out
  permissions.save_permissions()
  assert json.loads(settings_file.read_text())['permissions']['allow'] == []


def test_allow_always_is_remembered_and_persisted(answers, settings_file):
  answers('a')
  assert permissions.approve_tool_call('git__status', {}) is True
  assert permissions.approve_tool_call('git__status', {}) is True
  assert json.loads(settings_file.read_text())['permissions']['allow'] == ['git__status']


def test_deny_always_refuses_without_prompting(answers):
  answers('d')
  assert permissions.approve_tool_call('git__push', {}) is False
  assert permissions.approve_tool_call('git__push', {}) is False


def test_paths_outside_working_dir_always_prompt_and_cannot_be_remembered(answers):
  permissions.allowed_tools.add('fs__read')
  prompts = answers('a', 'y')
  assert permissions.approve_tool_call('fs__read', { 'path': '/etc/passwd' }) is True
  assert 'allow always' not in prompts[0]
  assert len(prompts) == 2
  assert permissions.approve_tool_call('fs__read', { 'path': 'inside.txt' }) is True
  assert len(prompts) == 2
