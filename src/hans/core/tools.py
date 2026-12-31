import asyncio
from hans.core import mcp_client, permissions, shell
from hans.core.ui import RED, COL_END

# tools provided by Hans itself, listed alongside the MCP tools
BUILTIN_TOOLS = [shell.SHELL_TOOL]

def tool_schemas() -> list[dict]:
  """Return the built-in tools and the tools discovered from the connected MCP servers, converted to
  the OpenAI-compatible function-calling schema.
  """
  schemas = []
  for tool in BUILTIN_TOOLS:
    schemas.append({
      'type': 'function',
      'function': {
        'name': f"{tool['server']}__{tool['name']}",
        'description': tool['description'],
        'parameters': tool['input_schema']
      }
    })
  for server_name, tool in mcp_client.tools:
    schemas.append({
      'type': 'function',
      'function': {
        'name': f'{server_name}__{tool.name}',
        'description': tool.description or '',
        'parameters': tool.input_schema
      }
    })
  return schemas

def tool_catalog() -> list[dict]:
  """Return all available tools as plain dicts with server, name, description and input_schema."""
  with mcp_client.tools_lock:
    discovered = list(mcp_client.tools)
  builtin = [dict(tool) for tool in BUILTIN_TOOLS]
  return builtin + [{ 'server': server_name, 'name': tool.name, 'description': tool.description or '', 'input_schema': tool.input_schema }
                    for server_name, tool in discovered]

def run_tool(tool_function, tool_args) -> dict:
  """Call the tool on the connected MCP server and return its result, if the user approves."""
  if tool_function == shell.SHELL_TOOL_FUNCTION:
    return shell.run_shell_tool(tool_args)
  if not permissions.approve_tool_call(tool_function, tool_args):
    return { 'error': 'The user denied permission to run this tool call.' }
  try:
    server_name, function_name = tool_function.split('__',1)
    return asyncio.run(mcp_client.call_mcp_tool(mcp_client.server_config[server_name], function_name, tool_args))
  except Exception as err:
    print(RED + f'Failed to call MCP tool {tool_function}: {err}' + COL_END)
    return { 'error': str(err) }
