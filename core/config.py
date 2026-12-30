import os
import re

# config files (providers.json, mcp.json, settings.json) are in the same dir as hans.py, which is the parent of this package
APP_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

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
