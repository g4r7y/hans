import json
import os
from hans.core import config, state
from hans.core.ui import BLUE, BR_CYAN, YELLOW, RED, BR_GREEN, GREEN, COL_END, BR_MAGENTA

# tool permissions remembered across sessions, keyed by '<server>__<tool>'
allowed_tools: set[str] = set()
denied_tools: set[str] = set()

def load_permissions():
  """Read tool permissions from the settings file."""
  allowed_tools.clear()
  denied_tools.clear()
  path = config.settings_path()
  try:
    with open(path, 'r') as f:
      settings = json.load(f)
    permissions = settings.get('permissions', {})
    if not isinstance(permissions, dict):
      raise ValueError("'permissions' must be an object")
    for key, target in (('allow', allowed_tools), ('deny', denied_tools)):
      names = permissions.get(key, [])
      if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError(f"'permissions.{key}' must be a list of tool names")
      target.update(names)
  except FileNotFoundError:
    pass
  except (json.JSONDecodeError, ValueError, AttributeError) as err:
    allowed_tools.clear()
    denied_tools.clear()
    print(f'{RED}Settings file: {path} is invalid ({err}). Saved tool permissions will not be used.{COL_END}')

def save_permissions():
  """Write tool permissions to the settings file."""
  path = config.settings_path()
  tmp_path = f'{path}.tmp'
  try:
    settings = {}
    try:
      with open(path, 'r') as f:
        settings = json.load(f)
    except FileNotFoundError:
      pass
    if not isinstance(settings, dict) or not isinstance(settings.get('permissions', {}), dict):
      raise ValueError('existing file has an unexpected structure, so it was not overwritten')
    settings['permissions'] = { **settings.get('permissions', {}), 'allow': sorted(allowed_tools), 'deny': sorted(denied_tools) }
    with open(tmp_path, 'w') as f:
      json.dump(settings, f, indent=2)
      f.write('\n')
    os.replace(tmp_path, path)
  except (OSError, ValueError) as err:
    print(f'{YELLOW}Could not save tool permissions to {path}: {err}{COL_END}')

PATH_ARG_KEYS = {
  'path', 'paths', 'file', 'files', 'file_path', 'filepath', 'relative_path', 'directory', 'dir', 'folder',
  'cwd', 'root', 'repo_path', 'repository', 'repo', 'source', 'destination', 'target', 'project', 'project_path',
}

def _paths_outside_working_dir(tool_args, key: str = '') -> list[str]:
  """Find any tool arguments that look like paths and resolve outside the working dir."""
  found = []
  if isinstance(tool_args, dict):
    # recursively check all items in dict
    for k, v in tool_args.items():
      found += _paths_outside_working_dir(v, str(k).lower())
  elif isinstance(tool_args, list):
    # recursively check all list items
    for v in tool_args:
      found += _paths_outside_working_dir(v, key)
  elif isinstance(tool_args, str) and tool_args and '://' not in tool_args:
    # got to a string, so check if it is an outside path
    looks_like_path = key in PATH_ARG_KEYS or os.path.isabs(tool_args) or tool_args.startswith('~')
    if looks_like_path and '\n' not in tool_args and not state.is_within_working_dir(tool_args):
      found.append(tool_args)
  return found

def approve_tool_call(tool_function: str, tool_args: dict) -> bool:
  """Ask the user to approve a tool call, remembering 'always' answers for the session.
  Calls with paths outside the working directory are always prompted for, and can't be remembered."""
  if tool_function in denied_tools:
    return False
  outside = _paths_outside_working_dir(tool_args)
  if tool_function in allowed_tools and not outside:
    return True
  print(f"{BR_MAGENTA}⚙ {BR_CYAN}Tool: {BLUE}{tool_function.replace('__', ' ')}{COL_END}")
  for k, v in tool_args.items():
    print(f"    {BLUE}{k}: {json.dumps(v, indent=2, ensure_ascii=False)}{COL_END}")

  if outside:
    print(f"{YELLOW}  warning: {BLUE}{', '.join(outside)}{COL_END}")
    print(f"{YELLOW}    outside the working directory{COL_END}")
    options = '[y]es / [n]o'
  else:
    options = '[y]es / [n]o / [a]llow always / [d]eny always'
  while True:
    try:
      answer = input(f"{BR_GREEN}Allow? {GREEN}{options}: {COL_END}").strip().lower()
    except (EOFError, KeyboardInterrupt):
      print()
      return False
    if answer in ('y', 'yes'):
      return True
    if answer in ('n', 'no'):
      return False
    if outside:
      continue
    if answer in ('a', 'allow'):
      allowed_tools.add(tool_function)
      denied_tools.discard(tool_function)
      save_permissions()
      return True
    if answer in ('d', 'deny'):
      denied_tools.add(tool_function)
      allowed_tools.discard(tool_function)
      save_permissions()
      return False
