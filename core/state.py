import os

# Runtime state shared across modules.

# code mode state. When this is enabled the LLM is given only 'search' and 'execute_code' tools. It is instructed
# to write Python (run in the Monty sandbox) to call MCP tools
codemode: bool = False

# the current working directory, changed with the /cd command. Tool calls and shell commands are constrained to it.
working_dir: str = os.path.realpath(os.getcwd())

def is_within_working_dir(value: str) -> bool:
  path = os.path.realpath(os.path.join(working_dir, os.path.expanduser(value)))
  return os.path.commonpath([path, working_dir]) == working_dir
