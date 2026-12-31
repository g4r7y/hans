import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.types import Tool, Root, ListRootsResult
from hans.core import config, state
from hans.core.ui import RED, DK_GREY, COL_END

# MCP server config, read from mcp.json file at startup
server_config: dict = {}

# tools fetched from MCP servers at startup: a flat list of (server_name, tool) tuples
tools: list[tuple[str, Tool]] = []

tools_lock = threading.Lock()


def _resolve_mcp_config(server_cfg: dict) -> dict:
  """Return a copy of a mcp server config with the ${cwd} placeholder replaced by the working directory."""
  def sub(value):
    return value.replace(config.CWD_PLACEHOLDER, state.working_dir) if isinstance(value, str) else value
  resolved = dict(server_cfg)
  for key in ('command', 'cwd', 'url'):
    if key in resolved:
      resolved[key] = sub(resolved[key])
  if 'args' in resolved:
    resolved['args'] = [sub(a) for a in resolved['args']]
  if resolved.get('env'):
    resolved['env'] = {k: sub(v) for k, v in resolved['env'].items()}
  return resolved

async def _list_mcp_roots(context) -> ListRootsResult:
  """For MCP servers that understand roots, tell server that the working dir is the root."""
  return ListRootsResult(roots=[Root(uri=Path(state.working_dir).as_uri(), name=os.path.basename(state.working_dir) or state.working_dir)])


@asynccontextmanager
async def _mcp_session(server_cfg: dict):
  server_cfg = _resolve_mcp_config(server_cfg)
  # determine the type of transport from the server's config
  if server_cfg.get('command'):
    transport = 'stdio' 
  elif server_cfg.get('url'):
    transport = 'http'
  else:
    transport = None

  # open a connection to the MCP server and yield an initialized session
  if transport == 'stdio':
    params = StdioServerParameters(command=server_cfg['command'], args=server_cfg.get('args', []), env=server_cfg.get('env'), cwd=server_cfg.get('cwd'))
    with open(os.devnull, 'w') as devnull:
      async with stdio_client(params, errlog=devnull) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, list_roots_callback=_list_mcp_roots) as session:
          await session.initialize()
          yield session

  elif transport == 'http':
    async with streamable_http_client(server_cfg['url']) as (read_stream, write_stream):
      async with ClientSession(read_stream, write_stream, list_roots_callback=_list_mcp_roots) as session:
        await session.initialize()
        yield session

  else:
    raise ValueError(f"invalid MCP server config")

async def _fetch_mcp_tools(server_cfg: dict) -> list:
  async with _mcp_session(server_cfg) as session:
    result = await session.list_tools()
    return result.tools

async def call_mcp_tool(server_cfg: dict, tool_function: str, tool_args: dict) -> dict:
  async with _mcp_session(server_cfg) as session:
    result = await session.call_tool(tool_function, tool_args)
    if result.structured_content is not None:
      return result.structured_content
    # if no structured content fall back to concatenating any text content blocks
    text = ''.join(block.text for block in result.content if block.type == 'text')
    return { 'result': text }

def _connect_mcp_server(server_name, server_cfg):        
    # Show connecting message
    print(f'{DK_GREY}Connecting to MCP server: {server_name}...{COL_END}')
    try:
        fetched = asyncio.run(_fetch_mcp_tools(server_cfg))
        with tools_lock:
            for tool in fetched:
                tools.append((server_name, tool))
        print(f'{DK_GREY}Connected to MCP server: {server_name} \u2714{COL_END}')
    except Exception as err:
        print(f'{RED}Failed to connect to MCP server {server_name}: {err}{COL_END}')


def connect_mcp_servers():
    global tools
    tools = []
    if not server_config:
        return
    threads = []
    for server_name, cfg in server_config.items():
        t = threading.Thread(target=_connect_mcp_server, args=(server_name, cfg), daemon=True)
        t.start()
        threads.append(t)
    # Do not join; return immediately

def _validate_mpc_server_config(server_cfg) -> str | None:
  if not isinstance(server_cfg, dict):
    return "entry must be an object"

  has_command = bool(server_cfg.get('command'))
  has_url = bool(server_cfg.get('url'))

  if not has_command and not has_url:
    return "must have either 'command' (stdio) or 'url' (http)"

  if has_command:
    if not isinstance(server_cfg['command'], str):
      return "'command' must be a string"
    if 'args' in server_cfg and not isinstance(server_cfg['args'], list):
      return "'args' must be a list"
    if 'env' in server_cfg and not isinstance(server_cfg['env'], dict):
      return "'env' must be an object"
    if 'cwd' in server_cfg and not isinstance(server_cfg['cwd'], str):
      return "'cwd' must be a string"

  if has_url and not isinstance(server_cfg['url'], str):
    return "'url' must be a string"

  return None

def load_mcp_config() -> dict:
  """Read the mcp servers config from json file."""
  global server_config
  # default to no mcp servers if file not found or other error in config
  server_config = {}

  path = config.mcp_path()
  try:
    with open(path, 'r') as f:
      mcp_config = json.load(f)
  except FileNotFoundError:
    pass
  except json.JSONDecodeError:
    print(f'{RED}MCP server config file: {path} does not contain valid JSON. MCP servers will not be used.{COL_END}')
  else:
    servers = mcp_config.get('mcpServers') or {}
    for server_name, server_cfg in servers.items():
      err = _validate_mpc_server_config(server_cfg)
      if server_name == config.BUILTIN_SERVER:
        err = f"'{config.BUILTIN_SERVER}' is reserved for Hans's built-in tools"
      if err:
        print(f'{RED}Invalid MCP server config for {server_name}: {err}. MCP server will not be used.{COL_END}')
      else:
        server_config[server_name] = server_cfg
