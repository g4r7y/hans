import os
import re
from hans.core import state

# Commands that run another command (or a script) given as an argument, so the command's key says nothing about what will run
SHELL_WRAPPERS = {
  'sudo', 'su', 'doas', 'env', 'eval', 'exec', 'source', '.', 'xargs', 'nohup', 'timeout', 'nice', 'ionice', 'watch', 'time',
  'command', 'builtin', 'setsid', 'stdbuf', 'strace', 'parallel', 'at', 'chroot', 'unshare', 'busybox',
  'sh', 'bash', 'zsh', 'dash', 'ksh', 'fish', 'csh', 'tcsh',
}
SHELL_KEYWORDS = {'if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'until', 'do', 'done', 'case', 'esac', 'function', 'select', '{', '}', '!', 'coproc'}
FIND_UNSAFE_ARGS = {'-exec', '-execdir', '-ok', '-okdir', '-delete', '-fprint', '-fprint0', '-fprintf', '-fls'}

# Tools whose first argument is a subcommand, mapped to the flags that take a value (so the value isn't mistaken for the subcommand)
SUBCOMMAND_TOOLS = {
  'git': {'-C', '--git-dir', '--work-tree', '--namespace', '--super-prefix'},
  'npm': {'--prefix', '-w', '--workspace', '--userconfig', '--registry'},
  'pnpm': {'-C', '--dir', '--filter', '-F', '--workspace-dir'},
  'yarn': {'--cwd'},
  'cargo': {'--manifest-path', '--target-dir', '-Z', '--config', '--color'},
  'go': {'-C'},
  'docker': {'-H', '--host', '-c', '--context', '--config', '-l', '--log-level'},
  'podman': {'-H', '--host', '-c', '--context', '--config', '-l', '--log-level'},
  'kubectl': {'-n', '--namespace', '--context', '--kubeconfig', '-s', '--server', '--cluster', '--user', '-v'},
  'helm': {'-n', '--namespace', '--kube-context', '--kubeconfig'},
  'terraform': set(),
  'pip': set(), 'pip3': set(),
  'uv': {'--directory', '--project', '-p', '--python', '--config-file'},
  'poetry': {'-C', '--directory'},
  'dotnet': set(),
  'gh': {'-R', '--repo'},
  'make': {'-C', '-f', '-I'},
  'mvn': {'-pl', '-f', '-P', '-T', '-s'},
  'gradle': {'-p', '-c', '--project-dir', '--settings-file'},
  'bundle': set(),
  'deno': set(),
  'bun': set(),
  'brew': set(), 'apt': set(), 'apt-get': set(), 'dnf': set(), 'yum': set(),
}
# Subcommands that run something else, so the next argument (script or package name) is part of the key too
SHELL_RUNNERS = {
  'npm': {'run', 'run-script', 'exec', 'x'},
  'pnpm': {'run', 'exec', 'dlx', 'x'},
  'yarn': {'run', 'exec', 'dlx'},
  'uv': {'run'},
  'poetry': {'run'},
  'bundle': {'exec'},
}
# Commands that run a package given as the first argument
SHELL_IMPLICIT_RUNNERS = {'npx', 'uvx', 'bunx', 'pnpx'}
SHELL_RISKY_FLAGS = {'git': {'-c'}, 'npx': {'-c', '--call', '-p', '--package'}}
SHELL_RISKY_SUBCOMMANDS = {'deno': {'eval'}}

SHELL_INTERPRETER = re.compile(r'^(python[\d.]*|pypy[\d.]*|node|nodejs|ruby|perl|php|lua|tsx|ts-node)$')
# letters which, in a single-dash flag cluster like -pe, mean the code is given inline
SHELL_INLINE_CODE_FLAGS = {'python': 'c', 'pypy': 'c', 'node': 'epr', 'nodejs': 'epr', 'ruby': 'eE', 'perl': 'eE', 'php': 'r', 'lua': 'e', 'tsx': 'ep', 'ts-node': 'ep'}
SHELL_INTERPRETER_VALUE_FLAGS = {'python': {'-W', '-X', '-Q'}, 'pypy': {'-W', '-X', '-Q'}}
SHELL_SUBCOMMAND = re.compile(r'^[A-Za-z][\w:-]*$')
SHELL_RUN_TARGET = re.compile(r'^[\w@./:+~-]+$')
SHELL_ENV_ASSIGNMENT = re.compile(r'^[A-Za-z_]\w*=')

class _ShellParser:
  """Splits a shell command into simple commands, separated by pipes, && etc, and notes any constructs
  where the real command can't be known from the text (substitutions, redirections, subshells...)."""

  def __init__(self, command: str):
    self.command = command
    self.segments: list[dict] = []
    self.risky: list[str] = []
    self.cur: list[str] = []
    self.in_word = False
    self.redirect: str | None = None
    self.seg = self._new_segment(0)

  @staticmethod
  def _new_segment(start: int) -> dict:
    return {'words': [], 'redirects': [], 'start': start, 'end': start}

  def _flag(self, reason: str):
    if reason not in self.risky:
      self.risky.append(reason)

  def _end_word(self):
    if not self.in_word:
      return
    text = ''.join(self.cur)
    self.cur, self.in_word = [], False
    if self.redirect:
      self.seg['redirects'].append((self.redirect, text))
      self.redirect = None
    else:
      self.seg['words'].append(text)

  def _end_segment(self, op_start: int, op_len: int):
    self._end_word()
    self.seg['end'] = op_start
    if self.seg['words'] or self.seg['redirects']:
      self.segments.append(self.seg)
    self.seg = self._new_segment(op_start + op_len)

  def _dollar(self, i: int):
    nxt = self.command[i + 1:i + 2]
    if nxt == '(':
      self._flag('command substitution')
    elif nxt and not nxt.isspace():
      self._flag('variable expansion')

  def parse(self) -> tuple[list[dict], list[str]]:
    cmd, n, i = self.command, len(self.command), 0
    while i < n:
      c = cmd[i]
      nxt = cmd[i + 1:i + 2]
      if c == '\\':
        if nxt == '\n':
          i += 2
          continue
        self.cur.append(nxt or '\\')
        self.in_word = True
        i += 2
      elif c == "'":
        j = cmd.find("'", i + 1)
        if j < 0:
          raise ValueError('unterminated single quote')
        self.cur.append(cmd[i + 1:j])
        self.in_word = True
        i = j + 1
      elif c == '"':
        i = self._double_quoted(i + 1)
      elif c == '`':
        self._flag('command substitution')
        self.cur.append(c)
        self.in_word = True
        i += 1
      elif c == '$':
        self._dollar(i)
        self.cur.append(c)
        self.in_word = True
        i += 1
      elif c in ' \t\r':
        self._end_word()
        i += 1
      elif c == '#' and not self.in_word:
        j = cmd.find('\n', i)
        i = n if j < 0 else j
      elif c == '\n' or c == ';':
        self._end_segment(i, 1)
        i += 1
      elif c == '|':
        length = 2 if nxt in ('|', '&') else 1
        self._end_segment(i, length)
        i += length
      elif c == '&' and nxt == '&':
        self._end_segment(i, 2)
        i += 2
      elif c == '&' and nxt != '>':
        self._flag('background process')
        self._end_segment(i, 1)
        i += 1
      elif c in '<>&':
        i = self._redirection(i)
      elif c in '()':
        self._flag('subshell or grouping')
        self._end_word()
        i += 1
      else:
        self.cur.append(c)
        self.in_word = True
        i += 1
    self._end_word()
    if self.redirect:
      raise ValueError('redirection has no target')
    self._end_segment(n, 0)
    return self.segments, self.risky

  def _double_quoted(self, i: int) -> int:
    cmd, n = self.command, len(self.command)
    self.in_word = True
    while True:
      if i >= n:
        raise ValueError('unterminated double quote')
      d = cmd[i]
      nxt = cmd[i + 1:i + 2]
      if d == '"':
        return i + 1
      if d == '\\' and nxt:
        if nxt in '"\\$`':
          self.cur.append(nxt)
          i += 2
        elif nxt == '\n':
          i += 2
        else:
          self.cur.append(d)
          i += 1
        continue
      if d == '`':
        self._flag('command substitution')
      elif d == '$':
        self._dollar(i)
      self.cur.append(d)
      i += 1

  def _redirection(self, i: int) -> int:
    cmd, n = self.command, len(self.command)
    # a preceding file descriptor number, as in 2>&1, belongs to the operator
    if self.in_word and ''.join(self.cur).isdigit():
      self.cur, self.in_word = [], False
    else:
      self._end_word()
    j = i + 1
    while j < n and cmd[j] in '<>&|' and j - i < 3:
      j += 1
    op = cmd[i:j]
    if op in ('<', '>') and cmd[j:j + 1] == '(':
      self._flag('process substitution')
      return j
    if '<<' in op:
      self._flag('here-document')
    self.redirect = op
    return j

def _shell_key(words: list[str]) -> tuple[str | None, list[str]]:
  """The permission key for a simple command, and reasons it is risky to remember a permission for it.
  The key is the executable plus the subcommand or script that picks what it does, such as 'git status' or 'ls'."""
  exe, args = words[0], words[1:]
  name = os.path.basename(exe)
  if SHELL_ENV_ASSIGNMENT.match(exe):
    return None, ['sets an environment variable for the command']
  if name in SHELL_WRAPPERS or exe in SHELL_KEYWORDS:
    return exe, [f'{exe} runs other commands or shell code']
  if '/' in exe:
    return exe, []
  if exe == 'find':
    unsafe = [a for a in args if a in FIND_UNSAFE_ARGS]
    return exe, [f'find {unsafe[0]} runs or changes things'] if unsafe else []
  if exe in SUBCOMMAND_TOOLS:
    return _subcommand_key(exe, args)
  if exe in SHELL_IMPLICIT_RUNNERS:
    return _runner_key(exe, args, set())
  if SHELL_INTERPRETER.match(exe):
    return _interpreter_key(exe, args)
  return exe, []

def _split_flags(args: list[str], value_flags: set[str]) -> list[str]:
  """The arguments that aren't flags (or the values of flags), up to and including the first non-flag argument that follows."""
  rest = []
  i = 0
  while i < len(args):
    a = args[i]
    if a == '--' or a.startswith('+'):
      i += 1
    elif a.startswith('-') and a != '-':
      i += 2 if a in value_flags else 1
    else:
      rest = args[i:]
      break
  return rest

def _subcommand_key(exe: str, args: list[str]) -> tuple[str | None, list[str]]:
  value_flags = SUBCOMMAND_TOOLS[exe]
  reasons = [f'{exe} {a} runs arbitrary code' for a in args if a in SHELL_RISKY_FLAGS.get(exe, ())]
  rest = _split_flags(args, value_flags)
  if not rest or not SHELL_SUBCOMMAND.match(rest[0]):
    return exe, reasons + [f'could not identify the {exe} subcommand']
  sub = rest[0]
  if sub in SHELL_RISKY_SUBCOMMANDS.get(exe, ()):
    reasons.append(f'{exe} {sub} runs arbitrary code')
  if sub in SHELL_RUNNERS.get(exe, ()):
    key, runner_reasons = _runner_key(f'{exe} {sub}', rest[1:], value_flags)
    return key, reasons + runner_reasons
  return f'{exe} {sub}', reasons

def _runner_key(prefix: str, args: list[str], value_flags: set[str]) -> tuple[str | None, list[str]]:
  """Key for a command that runs a script or package named by its first non-flag argument, like 'npm run test'."""
  exe = prefix.split()[0]
  reasons = [f'{exe} {a} runs arbitrary code' for a in args if a in SHELL_RISKY_FLAGS.get(exe, ())]
  rest = _split_flags(args, value_flags | SHELL_RISKY_FLAGS.get(exe, set()))
  if not rest:
    return prefix, reasons
  if not SHELL_RUN_TARGET.match(rest[0]):
    return prefix, reasons + [f'could not identify what {prefix} runs']
  return f'{prefix} {rest[0]}', reasons

def _interpreter_key(exe: str, args: list[str]) -> tuple[str | None, list[str]]:
  family = re.match(r'^[a-z-]+', exe).group(0)
  inline = SHELL_INLINE_CODE_FLAGS.get(family, 'c')
  value_flags = SHELL_INTERPRETER_VALUE_FLAGS.get(family, set())
  i = 0
  while i < len(args):
    a = args[i]
    if re.match(rf'^-[A-Za-z]*[{inline}]', a) or re.match(r'^--(eval|print|require|import|loader|experimental-loader)\b', a):
      return exe, [f'{exe} is given inline code or modules to load']
    if a == '-m' and family in ('python', 'pypy'):
      if i + 1 >= len(args):
        break
      module = args[i + 1]
      if module in SUBCOMMAND_TOOLS:
        key, reasons = _subcommand_key(module, args[i + 2:])
        return f'{exe} -m {key}', reasons
      return f'{exe} -m {module}', []
    if a in value_flags:
      i += 2
    elif a.startswith('-') and a != '-':
      i += 1
    else:
      if SHELL_RUN_TARGET.match(a):
        return f'{exe} {a}', []
      break
  return exe, [f'could not identify what {exe} runs']

PATH_IGNORED = {'/dev/null', '/dev/stdin', '/dev/stdout', '/dev/stderr'}

def _shell_outside_paths(words: list[str]) -> list[str]:
  """Words that look like paths and resolve outside the working directory."""
  found = []
  for w in words:
    if w.startswith('-'):
      if '=' not in w:
        continue
      w = w.split('=', 1)[1]
    if not w or '://' in w or w in PATH_IGNORED or '\n' in w:
      continue
    if (w.startswith(('/', '~')) or '..' in w.split('/')) and not state.is_within_working_dir(w):
      found.append(w)
  return found

def analyse_shell_command(command: str) -> tuple[list[dict], str | None]:
  """Break a shell command into simple commands, each with its permission key, risks and paths outside the working dir.
  Returns the list of these, or an error if the command can't be understood."""
  try:
    parsed, shell_risks = _ShellParser(command).parse()
  except ValueError as err:
    return [], f'Could not parse the command: {err}.'
  if not parsed:
    return [], 'The command is empty.'
  segments = []
  for seg in parsed:
    words = seg['words']
    key, risky = _shell_key(words) if words else (None, ['redirection without a command'])
    targets = []
    for op, target in seg['redirects']:
      if '>' in op or op == '<>':
        if not (target == '/dev/null' or (op.endswith('&') and (target.isdigit() or target == '-'))):
          risky.append('output redirection')
      if not (target.isdigit() or target == '-'):
        targets.append(target)
    outside = _shell_outside_paths(words + targets)
    if words and words[0] == 'cd' and not [w for w in words[1:] if not w.startswith('-')]:
      outside.append('~')
    segments.append({ 'text': command[seg['start']:seg['end']].strip(), 'key': key,
                      'risky': list(dict.fromkeys(risky)), 'outside': outside })
  segments[0]['risky'] = list(dict.fromkeys(segments[0]['risky'] + shell_risks))
  return segments, None
