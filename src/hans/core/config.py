import os
import re

# config files live under user's home directory. Or you can override with HANS_CONFIG_DIR
APP_DIR = os.environ.get('HANS_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.config', 'hans')

# server name of Hans's built-in tools, so it can't be used for an MCP server
BUILTIN_SERVER = 'hans'

CWD_PLACEHOLDER = '${cwd}'
ENV_PLACEHOLDER = re.compile(r'\$\{(\w+)\}')

def settings_path() -> str:
  return os.path.join(APP_DIR, 'settings.json')

def providers_path() -> str:
  return os.path.join(APP_DIR, 'providers.json')

def mcp_path() -> str:
  return os.path.join(APP_DIR, 'mcp.json')
