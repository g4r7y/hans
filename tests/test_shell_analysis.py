import pytest

from hans.core.shell_analysis import analyse_shell_command


def analyse(command):
  segments, err = analyse_shell_command(command)
  assert err is None, err
  return segments


@pytest.mark.parametrize('command, keys', [
  ('npm test -- --watch', ['npm test']),
  ('npm install', ['npm install']),
  ('npm run lint', ['npm run lint']),
  ('git status', ['git status']),
  ('ls -la src', ['ls']),
  ('python -m pytest -q', ['python -m pytest']),
  ('./node_modules/.bin/jest', ['./node_modules/.bin/jest']),
  ('ls | grep x && rm y', ['ls', 'grep', 'rm']),
  ('ls; pwd', ['ls', 'pwd']),
  ('echo hi 2>&1', ['echo']),
])
def test_permission_keys(command, keys):
  segments = analyse(command)
  assert [s['key'] for s in segments] == keys
  assert not any(s['risky'] or s['outside'] for s in segments)


@pytest.mark.parametrize('command', [
  'echo $(id)',
  'CI=1 npm test',
  'find . -delete',
  "python -c 'print(1)'",
  'echo hi > out.txt',
  'sudo ls',
])
def test_risky_commands(command):
  assert any(s['risky'] for s in analyse(command))


def test_env_assignment_has_no_key():
  assert analyse('CI=1 npm test')[0]['key'] is None


@pytest.mark.parametrize('command, outside', [
  ('cat /etc/passwd', ['/etc/passwd']),
  ('cat ../x', ['../x']),
  ('git -C .. push', ['..']),
])
def test_outside_working_dir(command, outside):
  assert analyse(command)[0]['outside'] == outside


def test_dev_null_is_not_outside():
  assert analyse('ls /dev/null')[0]['outside'] == []


def test_unbalanced_quote_is_an_error():
  segments, err = analyse_shell_command("echo 'unbalanced")
  assert err and 'Could not parse' in err
