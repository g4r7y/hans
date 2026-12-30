#!/usr/bin/env python3
import inspect
import os
import sys
import json
import argparse
from prompt_toolkit import PromptSession, ANSI
from prompt_toolkit.patch_stdout import patch_stdout
from core import config, state, providers, codemode, llm, mcp_client, permissions, shell, tools
from core.render import render_markdown, StreamPrinter
from core.usage import new_usage, sum_usage
from core.ui import (STOP_CHAR, WHITE, GREEN, BR_GREEN, YELLOW, BR_YELLOW, BR_CYAN, RED, DK_GREY, COL_END)

# when size of conversation exceeds this threshold the conversation will be compacted to reduce token usage
AUTO_COMPACT_THRESHOLD = 25


def get_tools() -> list[dict]:
  """The tools to offer the LLM: in code mode just search and execute_code, otherwise the built-in and MCP tools."""
  return codemode.CODEMODE_TOOLS if state.codemode else tools.tool_schemas()


# ---------- Context compaction -----------------------------------------------

def get_summary(current_model: dict, messages: list[dict[str, str]]):
  """Summarise the conversation history, using the configured compaction model (a smaller one), or else the current model."""
  system_message = { 'role': 'system', 'content': 'You are a concise chat bot' }
  user_message = { 'role': 'user', 'content': 'Condense the conversation history into a brief summary (100 words or less) that captures the essential information and context, focussing mainly on details provided by the user' }
  messages = [system_message] + messages + [user_message]
  model = current_model
  if providers.compaction_model_ref:
    compaction_model, err = providers.resolve_model(providers.compaction_model_ref)
    if err:
      print(f'{YELLOW}Compaction model unavailable ({err}) - using {current_model["ref"]}.{COL_END}')
    else:
      model = compaction_model
  answer, *_, usage = llm.prompt_llm(model, messages, get_tools())
  return answer, usage, model['ref']

# ---------- Agent loop and context management --------------------------------

class Chat:
  def __init__(self, initial_model: dict):
    self.conversation = []
    self.model = initial_model
    self.done = False
    self._reset_usage()
    self.session = PromptSession(
        ANSI(f"{BR_GREEN}>>> "),
        multiline=False # change to True if we want to allow CR in input
    )

  def _reset_usage(self):
    # token usage per model ref, for the whole session
    self.usage_by_model: dict[str, dict] = {}
    # token usage of the current user turn, which may span several requests
    self.turn_usage = new_usage()
    self.last_turn_usage = None

  def _record_usage(self, usage: dict | None, model_ref: str):
    """Take the turn usage tokens and increment the usage totals per model"""
    for target in (self.usage_by_model.setdefault(model_ref, new_usage()), self.turn_usage):
      target['requests'] += 1
      # usage is None if the provider didn't report it
      if usage is None:
        target['unreported'] += 1
        continue
      for key in ('prompt', 'completion', 'total', 'cached', 'reasoning'):
        target[key] += usage[key]
    if usage is not None:
      self.last_turn_usage = usage

  def _end_turn(self):
    """Show the tokens used by the user turn that has just finished."""
    turn = self.turn_usage
    if sys.stdout.isatty() and turn['requests']:
      session_total = sum_usage(self.usage_by_model.values())['total']
      partial = ' (partial, usage not reported)' if turn['unreported'] else ''
      print(f"{DK_GREY}tokens: input {turn['prompt']:,} · output {turn['completion']:,} · session {session_total:,}{partial}{COL_END}")
    self.turn_usage = new_usage()

  def show_usage(self):
    def requests_total(count: int) -> str:
      return f"{count} {'request' if count == 1 else 'requests'}"

    total = sum_usage(self.usage_by_model.values())
    if not total['requests']:
      print(f'{BR_CYAN}No requests made yet.{COL_END}')
      return
    print(f"{BR_CYAN}Token usage for current session:{COL_END}")
    print(f"{WHITE}  input:       {total['prompt']:>10,}  (cached {total['cached']:,}){COL_END}")
    print(f"{WHITE}  output:      {total['completion']:>10,}  (reasoning {total['reasoning']:,}){COL_END}")
    print(f"{WHITE}  total:       {total['total']:>10,}  ({requests_total(total['requests'])}){COL_END}")

    if self.last_turn_usage:
      u = self.last_turn_usage
      print(f"{BR_CYAN}\nToken usage for last prompt:{COL_END}")
      print(f"{WHITE}  input:       {u['prompt']:>10,}  (cached {u['cached']:,}){COL_END}")
      print(f"{WHITE}  output:      {u['completion']:>10,}  (reasoning {u['reasoning']:,}){COL_END}")
      print(f"{WHITE}  total:       {u['total']:>10,}{COL_END}")

    if len(self.usage_by_model) > 1:
      print(f'{BR_CYAN}\nToken usage by model:{COL_END}')
      for ref, u in self.usage_by_model.items():
        print(f"{YELLOW}{ref}{COL_END}")
        print(f"{WHITE}  input:       {u['prompt']:>10,}{COL_END}")
        print(f"{WHITE}  output:      {u['completion']:>10,}{COL_END}")
        print(f"{WHITE}  total:       {u['total']:>10,}  ({requests_total(u['requests'])}){COL_END}")
    if total['unreported']:
      print(f"{YELLOW}⚠ {requests_total(total['unreported'])} did not report usage – totals are partial.{COL_END}")

  def _system_message(self):
    main_clause = "You are a helpful assistant called Hans. Please answer questions briefly and professionally, without asking follow up questions. Format all responses using markdown. Don't use markdown tables with more than 4 columns."
    stop_clause = f" You must finish each answer with a '{STOP_CHAR}' stop character."
    prompt = main_clause + (stop_clause if self.model['stop_char'] else '')
    if not self.model['tools']:
      return { 'role': 'system', 'content': prompt }
    if state.codemode:
      prompt += (f" You are in Code Mode. You have two tools: search and execute_code. To do anything, write Python code. "
                 f"The code runs in a sandbox that supports a subset of Python (no third-party libraries, limited standard library, no file or network access). "
                 f"First use search to find the tools you need and their input schemas, then use execute_code, "
                 f"which provides call_tool(server, tool, args) to call them. Do several tool calls in one script, using loops and try/except, "
                 f"and return only what is needed. Use print() for output; the last expression is also returned. "
                 f"Once you have answered, tool calls and their outputs are removed from the conversation to save space. "
                 f"A note is added in their place with the code you ran successfully, and any shell commands that were run. "
                 f"To get the data again, or to act on it, call the tools again. "
                 f"The available servers are: {', '.join([config.BUILTIN_SERVER] + list(mcp_client.server_config))}. "
                 f"To run a shell command such as a build or test, use call_tool('{config.BUILTIN_SERVER}', '{shell.SHELL_TOOL_NAME}', {{'command': ...}}), which returns exit_code, stdout and stderr.")
    else:
      prompt += (f" You can run non-interactive shell commands, such as builds and tests, using the {shell.SHELL_TOOL_FUNCTION} tool."
                 f" Once you have answered, tool calls and their outputs are removed from the conversation to save space."
                 f" A note is added in their place listing the shell commands that were run and how they ended."
                 f" Run a command again if you need its output.")
    prompt += f" The current working directory is {state.working_dir}. The user will be asked to confirm any tool calls that go outside the working directory, and any new shell commands."

    return {
      'role': 'system',
      'content': prompt
    }

  def start(self, initial_prompt: str, one_shot: bool):
    self.conversation.append(self._system_message())
    prompt = initial_prompt

    # Long responses from llama will be truncated, so when we detect truncation we do a continuation prompt.
    # System prompt asks for a stop character so we can detect truncation, or for OpenAI etc. we check for it reaching max_tokens.
    # Either way, we limit the number of continuation requests in case the model fails to stop.
    truncated = False
    truncation_count = 0
    TRUNCATION_LIMIT = 5

    # tracks the conversation message index where tool_calls started, so tool calls can be pruned afterwards
    tool_call_start = None
    # a record of the pruned tool calls (executed code in code mode, and shell commands) that is included with the final answer
    tool_note = ''

    # limits consecutive turns with tool call errors, so a model can't loop forever
    bad_tool_calls = 0
    TOOL_ERROR_LIMIT = 3

    if len(prompt):
      self.conversation.append({ 'role': 'user', 'content': prompt })
      ask_prompt = False
    else:
      ask_prompt = True

    while not self.done:
      if ask_prompt:
        # get user prompt 
        # patch_stdout lets background threads print without corrupting the prompt
        with patch_stdout(raw=True):
          prompt = self.session.prompt()
        if (prompt[:1] == '/'):
          self._dispatch_command(prompt[1:])
          ask_prompt = True
          continue
          
        bad_tool_calls = 0
        self.turn_usage = new_usage()
        self.conversation.append({ 'role': 'user', 'content': prompt })

      printer = StreamPrinter()
      answer, reasoning, reasoning_key, truncated, tool_calls, usage = llm.prompt_llm(self.model, self.conversation, get_tools(), printer.on_text, printer.on_reasoning)
      printer.finish()
      self._record_usage(usage, self.model['ref'])
      
      if tool_calls:
        if tool_call_start is None:
          tool_call_start = len(self.conversation)
        assistant_message = { 'role': 'assistant', 'content': '', 'tool_calls': tool_calls }
        if reasoning: # add chain-of-thought to assistant message - needed for tool calls next time round
          assistant_message[reasoning_key] = reasoning
        self.conversation.append(assistant_message)
        turn_had_bad_call = False
        for tc in tool_calls:
          fn = tc['function']['name']
          raw_args = tc['function'].get('arguments') or '{}'  # some models send '' for no-arg tools
          try:
            args = json.loads(raw_args)
            if not isinstance(args, dict):
              raise ValueError('arguments must be a JSON object')
          except (json.JSONDecodeError, ValueError) as err:
            # model gave invalid tool arguments, so reply with an error result so the model can retry
            turn_had_bad_call = True
            print(f'{RED}Invalid arguments for tool {fn}: {err}{COL_END}')
            hint = ' The arguments appear to have been truncated, use smaller inputs.' if truncated else ''
            content = json.dumps({ 'error': f'Invalid JSON arguments: {err}. Received: {raw_args[:500]}.{hint} '
                                            'Retry the call with valid JSON arguments.' })
          else:
            if state.codemode and fn in codemode.CODEMODE_TOOL_NAMES:
              result, malformed = codemode.run_codemode_tool(fn, args)
              turn_had_bad_call = turn_had_bad_call or malformed
            else:
              print(f"{DK_GREY}Calling tool: {fn.replace('__', ' ')} {args}{COL_END}")
              result = tools.run_tool(fn, args)
            content = json.dumps(result)
          self.conversation.append({ 'role': 'tool', 'tool_call_id': tc['id'], 'name': fn, 'content': content })

        bad_tool_calls = bad_tool_calls + 1 if turn_had_bad_call else 0
        if bad_tool_calls >= TOOL_ERROR_LIMIT:
          print(f'{RED}Too many invalid tool calls, giving up.{COL_END}')
          self.conversation = self.conversation[:tool_call_start]
          tool_call_start = None
          shell.shell_runs.clear()
          bad_tool_calls = 0
          self._end_turn()
          if one_shot:
            exit()
          ask_prompt = True
          continue

        ask_prompt = False
        continue
      
      # if we were making tool_calls, then at this point the tool calling is over and answer should contain the final result 
      if tool_call_start is not None:
        # we can now prune the tool_calls and tool results to save tokens.
        # for codemode we condense multiple tool calls down to a record containing the executed code so the model knows what it did.
        # shell commands are also recorded, as their effects persist and the model needs to know they were run.
        tool_note = (codemode.codemode_record(self.conversation[tool_call_start:]) if state.codemode else '') + shell.shell_record()
        shell.shell_runs.clear()
        self.conversation = self.conversation[:tool_call_start]
        tool_call_start = None
      
      if answer is None:
        answer = ''

      if tool_note and answer.strip():
        # prepend the answer with the note of what was run to produce it
        answer = tool_note + answer
      tool_note = ''

      if not answer.strip():
        # no answer and no tool calls, so there is nothing to add to the conversation
        print(f'No response, try again.\n')
        self._end_turn()
        if one_shot:
          exit()
        if truncation_count > 0:
          # abandon continuation, remove the last 'Please continue' prompt from history
          self.conversation = self.conversation[:-1]
          truncation_count = 0
        ask_prompt = True
        continue

      truncated = truncated and truncation_count < TRUNCATION_LIMIT

      if (one_shot and not truncated):
        self._end_turn()
        exit()
        continue

      assistant_content = answer
      if truncation_count > 0:
        # we've already done a continuation prompt, so strip the last assistant and user prompt from history,
        # and concat the previous partial answer with the current continued answer
        previous = self.conversation[-2]['content']
        self.conversation = self.conversation[:-2]
        assistant_content = previous + answer

      self.conversation.append({ 'role': 'assistant', 'content': assistant_content })

      if truncated:
        print(f'...\n')
        self.conversation.append({ 'role': 'user', 'content': 'Please continue.' })
        truncation_count += 1
        ask_prompt = False
      else:
        truncation_count = 0
        ask_prompt = True

      if len(self.conversation) > AUTO_COMPACT_THRESHOLD:
        # compact conversation to reduce token usage
        self.compact()

      if ask_prompt:
        # the final answer is complete (compaction included), not mid tool loop or continuation
        self._end_turn()

  def clear(self):
    self.conversation = []
    self.conversation.append(self._system_message())
    self._reset_usage()
    print(f'{BR_CYAN}Conversation cleared.{COL_END}')

  def compact(self):
    conv_len = len(self.conversation)
    # the minimum number of messages to keep in conversation after compacting 
    MIN_MESSAGES = 10
    # only compact if conversation is big enough (also allowing for system message and a couple of exchanges)
    if conv_len < MIN_MESSAGES + 5: 
      print(f'{BR_CYAN}Compaction not needed.{COL_END}')
      return
    # the index which we compact to
    compaction_index = conv_len - MIN_MESSAGES
    # keeping initial system prompt, summarise oldest messages
    summary, usage, summary_model_ref = get_summary(self.model, self.conversation[1:compaction_index])
    self._record_usage(usage, summary_model_ref)
    summary_message = { 'role': 'assistant', 'content': summary }
    self.conversation = [self._system_message()] + [summary_message] + self.conversation[compaction_index:]
    print(f'{BR_CYAN}Conversation compacted.{COL_END}')

  def _print_models(self):
    print(f'{BR_CYAN}Current model: {WHITE}{self.model["ref"]}{COL_END}')
    print(f'{BR_CYAN}Available models:{COL_END}')
    for pname, refs in providers.available_models().items():
      model_list = '\n    '.join(ref.split('/', 1)[1] for ref in refs)
      print(f'{BR_YELLOW}  {pname}/\n{WHITE}    {model_list}{COL_END}')

  def set_model(self, cmd_args):
    # reload providers config so any edits or env var changes can take effect
    err = providers.load_providers_config()
    if err:
      print(f'{RED}{err}{COL_END}')
      print(f'{YELLOW}Using previously loaded providers config.{COL_END}')
    if len(cmd_args)==0:
      self._print_models()
      return
    model, err = providers.resolve_model(cmd_args[0])
    if err:
      print(f'{RED}{err}{COL_END}')
      self._print_models()
      return
    self.model = model
    if len(self.conversation) > 0:
      # system message can be model dependent, so update it
      self.conversation[0] = self._system_message()
    print(f'{BR_CYAN}Model changed to: {self.model["ref"]}{COL_END}')

  def change_dir(self, cmd_args):
    if len(cmd_args) == 0:
      # no args, so just show the current directory
      print(f'{BR_CYAN}Working directory: {state.working_dir}{COL_END}')
      return
    target = os.path.realpath(os.path.join(state.working_dir, os.path.expanduser(' '.join(cmd_args))))
    if not os.path.isdir(target):
      print(f'{BR_CYAN}Not a directory: {target}{COL_END}')
      return
    state.working_dir = target
    os.chdir(state.working_dir)
    if len(self.conversation) > 0:
      # update the system message so it has the new working directory
      self.conversation[0] = self._system_message()
    print(f'{BR_CYAN}Working directory changed to: {state.working_dir}{COL_END}')

  def _quit(self):
    self.done = True
    print(f'{BR_CYAN}Bye!{COL_END}')

  def _dispatch_command(self, command: str):
    commands = {
      'cd': self.change_dir,
      'clear': self.clear,
      'compact': self.compact,
      'model': self.set_model,
      'usage': self.show_usage,
      'quit': self._quit,
    }

    cmd_parts = command.split(' ')
    handler = commands.get(cmd_parts[0].lower())
    if handler:
      if len(inspect.signature(handler).parameters) == 0:
        handler()
      else:
        handler(cmd_parts[1:])
    else:
      command_list = '\n/'.join(commands.keys())
      print(f'{BR_CYAN}Available commands: \n{WHITE}/{command_list}{COL_END}')
    print('')
      

def image_to_text(prompt: str, image_filename: str, one_shot: bool):
  """image-to-text is a special case. It always uses a specific Workers AI model via a native endpoint"""
  if len(prompt)==0:
    prompt = f'Please describe the image in the attached file {image_filename}'
  with open(image_filename, "rb") as file:
    blob = file.read()
    payload = {
      "image": list(blob),
      "prompt": prompt,
      "max_tokens": 1024,
    }

  IMAGE_MODEL = '@cf/llava-hf/llava-1.5-7b-hf'
  cloudFlareAccount = os.environ.get('CLOUDFLARE_ACCOUNT')
  if cloudFlareAccount == None:
    print('You need to set CLOUDFLARE_ACCOUNT env var with your account ID.')
    exit(1)
  apiToken = os.environ.get('CLOUDFLARE_API_TOKEN')
  if apiToken == None:
    print('You need to set CLOUDFLARE_API_TOKEN with your CloudFlare Workers AI API token.')
    exit(1)
  creds = { 'account': cloudFlareAccount, 'token': apiToken }

  answer = llm.synchronous_llm_request(creds, IMAGE_MODEL, payload)
  if len(answer):
    print(render_markdown(answer))


def main():
  try:
    parser = argparse.ArgumentParser(description=f'{BR_GREEN}Hans 🐴 {GREEN}Your command-line AI assistant{COL_END}')
    parser.add_argument('text', type=str, nargs='*', default=[], help='initial question to ask.')
    parser.add_argument('-q', '--quick', action='store_true', help='quick mode. Ask a single question then exit. If not set, defaults to conversation mode.')
    parser.add_argument('-m', '--model', type=str, default=None, metavar='MODEL', help='choose which model to use. Models are defined in providers.json. Model should be specified as <provider>/<model-name> or just <model-name> if unique. Defaults to defaultModel from providers.json, or the first model listed.')
    parser.add_argument('-i', '--image', type=str, default='',  help='Path to an image file, for image-to-text inference (using llava model).')
    parser.add_argument('--codemode', action='store_true', help='code mode. Instead of exposing every MCP tool to the model, expose only search and execute_code tools. The model writes Python that calls MCP tools, run in a Monty sandbox.')
    args = parser.parse_args()
    # take any command line text
    prompt = ' '.join(args.text)
    if not sys.stdin.isatty():
      # append any piped stdin
      prompt = prompt + ' ' + sys.stdin.read()
    if len(args.image):
      if not os.path.exists(args.image):
        argparse.ArgumentParser().error(f"Image file '{args.image}' not found.")
      image_to_text(prompt, args.image, args.quick)
    else:
      err = providers.load_providers_config()
      if err:
        print(f'{RED}{err}{COL_END}')
        sys.exit(1)
      model, err = providers.resolve_model(args.model or providers.initial_model_ref())
      if err:
        print(f'{RED}{err}{COL_END}')
        sys.exit(1)
      mcp_client.load_mcp_config()
      permissions.load_permissions()
      state.codemode = args.codemode
      mcp_client.connect_mcp_servers()
      chat = Chat(model)
      chat.start(prompt, args.quick)
  except (KeyboardInterrupt, EOFError):
    print(YELLOW + '\nExiting...' + COL_END + '\n')
    sys.exit(0)


if __name__ == '__main__':
  main()
