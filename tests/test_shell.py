import json

from hans.core import agent, permissions, shell, state


def run(command, **extra):
  return shell.run_shell_tool({ 'command': command, **extra })


def test_run_shell_captures_output_and_exit_code(answers):
  answers('y')
  result = run('echo hi; echo oops >&2; exit 3')
  assert result == { 'exit_code': 3, 'stdout': 'hi\n', 'stderr': 'oops\n' }


def test_runs_in_working_dir(answers):
  answers('y')
  assert run('pwd')['stdout'].strip() == state.working_dir


def test_cd_command_changes_where_commands_run(answers, tmp_path, monkeypatch):
  monkeypatch.chdir(tmp_path)  # restores the real cwd afterwards, as /cd calls os.chdir
  (tmp_path / 'work' / 'sub').mkdir()
  chat = agent.Chat({ 'tools': True, 'stop_char': False, 'ref': 'test/model' })
  chat.change_dir(['sub'])
  answers('y')
  assert run('pwd')['stdout'].strip() == str(tmp_path / 'work' / 'sub')


def test_timeout_kills_command(answers):
  answers('y')
  result = run('sleep 30', timeout=1)
  assert 'timed out' in result['error']


def test_long_output_keeps_head_and_tail(answers):
  answers('y')
  result = run("python3 -c \"print('a'*20000); print('END')\"")
  assert result['stdout'].startswith('a' * 100)
  assert 'bytes omitted' in result['stdout']
  assert result['stdout'].rstrip().endswith('END')


def test_invalid_arguments():
  assert 'error' in shell.run_shell_tool({})
  assert 'error' in shell.run_shell_tool({ 'command': '  ' })
  assert 'error' in shell.run_shell_tool({ 'command': 'ls', 'timeout': 99999 })


def test_unparseable_command_is_returned_to_model():
  assert 'Could not parse' in shell.run_shell_tool({ 'command': "echo 'x" })['error']


def test_allow_always_is_persisted_and_covers_variations(answers, settings_file):
  prompts = answers('a')
  run('echo one')
  assert len(prompts) == 1
  assert json.loads(settings_file.read_text())['permissions']['allow'] == ['shell(echo)']
  run('echo two three')
  assert len(prompts) == 1


def test_deny_always_refuses_without_prompting(answers, settings_file):
  prompts = answers('d')
  assert 'denied' in run('echo one')['error']
  assert json.loads(settings_file.read_text())['permissions']['deny'] == ['shell(echo)']
  assert 'denied' in run('echo two')['error']
  assert len(prompts) == 1


def test_each_part_of_a_chain_needs_permission(answers):
  permissions.allowed_tools.add('shell(echo)')
  prompts = answers('y')
  result = run('echo a && pwd')
  assert result['exit_code'] == 0
  assert len(prompts) == 1


def test_risky_command_always_prompts_and_cannot_be_remembered(answers):
  permissions.allowed_tools.add('shell(echo)')
  prompts = answers('y', 'y')
  run('echo $(echo hi)')
  run('echo $(echo hi)')
  assert len(prompts) == 2
  assert 'allow always' not in prompts[0]


def test_denied_prompt_does_not_run(answers, tmp_path):
  answers('n')
  marker = tmp_path / 'work' / 'marker'
  assert 'denied' in run(f'touch {marker.name}')['error']
  assert not marker.exists()


def test_shell_record_lists_outcomes(answers):
  answers('y', 'n')
  run('exit 2')
  run('echo skipped')
  note = shell.shell_record()
  assert note.startswith('[Shell commands run for this answer')
  assert 'exit 2\n# exit code 2' in note
  assert 'echo skipped\n# not run: the user denied permission' in note
