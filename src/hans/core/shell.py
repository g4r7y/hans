import os
import shutil
import signal
import subprocess
import threading
from hans.core import config, permissions, state
from hans.core.shell_analysis import analyse_shell_command
from hans.core.ui import CYAN, YELLOW, DK_GREY, COL_END

SHELL_TOOL_NAME = 'run_shell'
SHELL_TOOL_FUNCTION = f'{config.BUILTIN_SERVER}__{SHELL_TOOL_NAME}'
SHELL_DEFAULT_TIMEOUT = 120
SHELL_MAX_TIMEOUT = 600
# bytes kept from the start and from the end of each output stream
SHELL_OUTPUT_KEEP = 5000

SHELL_TOOL = {
  'server': config.BUILTIN_SERVER,
  'name': SHELL_TOOL_NAME,
  'description': f'Run a non-interactive bash command in the working directory and return its exit_code, stdout and stderr. '
                 f'There is no stdin, so avoid commands that prompt or watch for changes. Use it for things like running tests or builds. '
                 f'The user is asked to approve each new command. Pipes and && are allowed, but each part is approved separately. '
                 f'Long output is shortened, keeping the start and end. Default timeout is {SHELL_DEFAULT_TIMEOUT} seconds.',
  'input_schema': {
    'type': 'object',
    'properties': {
      'command': { 'type': 'string', 'description': 'The bash command to run.' },
      'timeout': { 'type': 'integer', 'description': f'Seconds before the command is killed (default {SHELL_DEFAULT_TIMEOUT}, max {SHELL_MAX_TIMEOUT}).' },
    },
    'required': ['command']
  }
}

def _shell_permission(key: str) -> str:
  return f'shell({key})'

def approve_shell_command(command: str, segments: list[dict]) -> str | None:
  """Ask the user to approve a shell command, unless every part of it is already allowed.
  Returns None if it can run, or a message saying why not. Permissions are remembered per key, so one allowed command
  covers its variations, but each part of a chain needs its own. Risky commands and paths outside the working directory
  are always prompted for, and can't be remembered."""
  for seg in segments:
    if seg['key'] and _shell_permission(seg['key']) in permissions.denied_tools:
      return f"The user has denied permission to run '{seg['key']}' commands."
  risky = any(seg['risky'] for seg in segments)
  outside = any(seg['outside'] for seg in segments)
  new_keys = list(dict.fromkeys(s['key'] for s in segments if s['key'] and _shell_permission(s['key']) not in permissions.allowed_tools))
  if not (risky or outside or new_keys):
    return None

  print(f'{CYAN}Shell command requested:{COL_END}')
  print(f'{YELLOW}{command}{COL_END}')
  if len(segments) > 1 or risky or outside:
    for seg in segments:
      if seg['key'] and not seg['risky'] and not seg['outside'] and seg['key'] not in new_keys:
        print(f"{DK_GREY}  allowed: {seg['text']}{COL_END}")
      elif seg['key'] and not seg['risky'] and not seg['outside']:
        print(f"{CYAN}  new: {seg['text']}  ({seg['key']}){COL_END}")
      else:
        print(f"{YELLOW}  needs approval: {seg['text']}{COL_END}")
      for reason in seg['risky']:
        print(f'{YELLOW}    risky: {reason}{COL_END}')
      if seg['outside']:
        print(f"{YELLOW}    outside the working directory ({state.working_dir}): {', '.join(seg['outside'])}{COL_END}")
  if risky or outside:
    options = '[y]es / [n]o'
  elif len(new_keys) == 1:
    options = '[y]es / [n]o / [a]llow always / [d]eny always'
  else:
    options = '[y]es / [n]o / [a]llow always (all new)'
  while True:
    try:
      answer = input(f'{CYAN}Allow? {options}: {COL_END}').strip().lower()
    except (EOFError, KeyboardInterrupt):
      print()
      break
    if answer in ('y', 'yes'):
      return None
    if answer in ('n', 'no'):
      break
    if risky or outside:
      continue
    if answer in ('a', 'allow'):
      for key in new_keys:
        permissions.allowed_tools.add(_shell_permission(key))
        permissions.denied_tools.discard(_shell_permission(key))
      permissions.save_permissions()
      return None
    if answer in ('d', 'deny') and len(new_keys) == 1:
      permissions.denied_tools.add(_shell_permission(new_keys[0]))
      permissions.allowed_tools.discard(_shell_permission(new_keys[0]))
      permissions.save_permissions()
      break
  return 'The user denied permission to run this command.'

class _StreamCapture(threading.Thread):
  """Reads a process output stream, keeping only the start and end so a runaway command can't fill memory."""
  def __init__(self, stream):
    super().__init__(daemon=True)
    self.stream = stream
    self.head = bytearray()
    self.tail = bytearray()
    self.total = 0

  def run(self):
    while True:
      chunk = self.stream.read1(65536)
      if not chunk:
        return
      self.total += len(chunk)
      if len(self.head) < SHELL_OUTPUT_KEEP:
        take = SHELL_OUTPUT_KEEP - len(self.head)
        self.head += chunk[:take]
        chunk = chunk[take:]
      self.tail += chunk
      if len(self.tail) > SHELL_OUTPUT_KEEP:
        del self.tail[:len(self.tail) - SHELL_OUTPUT_KEEP]

  def text(self) -> str:
    omitted = self.total - len(self.head) - len(self.tail)
    head = self.head.decode('utf-8', errors='replace')
    tail = self.tail.decode('utf-8', errors='replace')
    return f'{head}\n[... {omitted} bytes omitted ...]\n{tail}' if omitted > 0 else head + tail

def _kill_process_group(proc: subprocess.Popen):
  for sig in (signal.SIGTERM, signal.SIGKILL):
    try:
      os.killpg(proc.pid, sig)
    except ProcessLookupError:
      return
    try:
      proc.wait(timeout=2)
      return
    except subprocess.TimeoutExpired:
      continue

def run_shell(command: str, timeout: int) -> dict:
  """Run a bash command in the working directory, returning its exit code and output."""
  print(f'{DK_GREY}Running command, Ctrl-C to stop it.{COL_END}')
  try:
    proc = subprocess.Popen([shutil.which('bash') or '/bin/sh', '-c', command], cwd=state.working_dir, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
  except OSError as err:
    return { 'error': f'Could not start the command: {err}' }
  out, err = _StreamCapture(proc.stdout), _StreamCapture(proc.stderr)
  out.start()
  err.start()
  problem = None
  try:
    proc.wait(timeout=timeout)
  except subprocess.TimeoutExpired:
    problem = f'The command timed out after {timeout} seconds and was killed.'
  except KeyboardInterrupt:
    problem = 'The user stopped the command.'
  if problem:
    _kill_process_group(proc)
  out.join(timeout=2)
  err.join(timeout=2)
  result = { 'exit_code': proc.returncode, 'stdout': out.text(), 'stderr': err.text() }
  if problem:
    result['error'] = problem
    print(f'{YELLOW}{problem}{COL_END}')
  else:
    print(f'{DK_GREY}Exit code {proc.returncode}{COL_END}')
  return result

# shell commands attempted since the last answer, so a note of them can replace the tool calls that get pruned from the history
shell_runs: list[tuple[str, str]] = []
SHELL_RECORD_COMMAND_LIMIT = 500

def shell_record() -> str:
  """Create a record of the shell commands attempted for an answer and how they ended, so the model knows what it did in earlier turns."""
  if not shell_runs:
    return ''
  lines = []
  for command, outcome in shell_runs:
    if len(command) > SHELL_RECORD_COMMAND_LIMIT:
      command = command[:SHELL_RECORD_COMMAND_LIMIT] + ' ... [truncated]'
    lines += [command, f'# {outcome}']
  return '[Shell commands run for this answer (outputs not kept):]\n```bash\n' + '\n'.join(lines) + '\n```\n\n'

def run_shell_tool(tool_args: dict) -> dict:
  """The built-in shell tool: validate the arguments, get the user's approval, then run the command."""
  command = tool_args.get('command')
  if not isinstance(command, str) or not command.strip():
    return { 'error': "Missing required argument 'command': a non-empty string." }
  timeout = tool_args.get('timeout', SHELL_DEFAULT_TIMEOUT)
  if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= SHELL_MAX_TIMEOUT:
    return { 'error': f"'timeout' must be a whole number of seconds from 1 to {SHELL_MAX_TIMEOUT}." }
  segments, err = analyse_shell_command(command)
  if err:
    return { 'error': err }
  denied = approve_shell_command(command, segments)
  if denied:
    shell_runs.append((command, 'not run: the user denied permission'))
    return { 'error': denied }
  result = run_shell(command, timeout)
  shell_runs.append((command, result['error'] if 'error' in result else f"exit code {result['exit_code']}"))
  return result
