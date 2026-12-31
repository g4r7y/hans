# Hans

## Overview

**Hans is a lightweight command-line LLM client.**

Named after the seemingly clever horse.
It can be used as a coding assistant or general chatbot.

It supports:
* multiple inference providers (e.g. CloudFlare Workers AI, AWS Bedrock, OpenRouter)
* any model that has an OpenAI-compatible chat completions endpoint
* authentication via API token only (not OAuth)
* rendering of markdown responses, with syntax highlighting
* streaming
* reasoning
* context management, auto-compaction
* token usage reporting
* MCP tool calling
* MCP tool call permissions
* built-in tool for running shell commands
* shell command permissions
* Code Mode, using model-generated Python to run tools

## Requirements

* Python 3.x
* An account and API key with at least one provider, e.g. CloudFlare with Workers AI API enabled

## Setup

### Quick install

You can install straight from this repo using pipx:

```bash
pipx install git+https://github.com/g4r7y/hans.git
```

### Development install

Checkout the project locally, then create and activate a virtual environment with venv:

```bash
python3 -m venv ./myenv
source ./myenv/bin/activate
```

Then, for an editable install:

```bash
pip install -e .
```

### Config files

Config files live in `~/.config/hans/` (override with the `HANS_CONFIG_DIR` environment variable to use a different path).

* `providers.json` - this is required to define your inference provider and models. See [Providers and models](#providers-and-models).
  
  Copy `config/providers.json.example` to `~/.config/hans/providers.json` and edit it.

  Set the environment variable(s) referenced as `${VAR}` in `baseUrl` and `apiKey` for the providers you use. 
  For example, for the CloudFlare provider:
  * `CLOUDFLARE_ACCOUNT`: Your CloudFlare account ID
  * `CLOUDFLARE_API_TOKEN`: Your CloudFlare Workers AI API token

* `mcp.json` - this is optional if you want to use MCP tools. See [MCP servers](#mcp-servers).

  Copy `config/mcp.json.example` to `~/.config/hans/mcp.json` and edit it.

* `settings.json` - this will be created when settings are saved, such as permissions.


## Usage

```bash
hans --help
```

### Conversation mode

```bash
hans
```

By default, conversation mode is used. In conversation mode, it will continuously prompt the user for input, building up the conversation context.

### Quick mode

```bash
hans -q
```
If -q is given, then quick mode is used, where it prompts the LLM once then exits.

### Prompt text

You can provide your prompt text as a command line argument. For example:

```bash
hans -q Tell me about horses
```

You can also pipe in a prompt from another command. For example:

```bash
echo "What colour is the sky?" | hans -q
```

And you can combine command line arguments with file redirected to stdin:

```bash
hans Please can you solve this mathematical problem < maths.txt
```

### Image to text mode

Use the -i option for image-to-text inference. In this mode, the CloudFlare Workers AI, llava model is used, so you will need to set the CLOUDFLARE_ACCOUNT and CLOUDFLARE_API_TOKEN environment variables.

```bash
hans -i horse.png 
```

You can provide your own prompt for a more specific description:

```bash
hans -i horses.jpg Please extract the name and number of each horse
```

### Prompt commands

Commands can be entered at the chat prompt using the `/` prefix:

* `/cd <dir>`: Change the working directory. No argument shows the current working directory. See [file access](#file-system-access)
* `/clear`: Clear the conversation history and start a new conversation.
* `/compact`: Compact the conversation history.
* `/model <model>`: Change the current model. No argument shows the current model and the available models.
* `/usage`: Show token usage for the session (totals, and per model if you have switched models). Providers that don't report usage are flagged as partial.
* `/quit` : Exit.
  
## Providers and models

Providers and their models are defined in `providers.json`, in the same directory as the main script. See the [example providers config](./providers.json.example) to get started.

Provider settings:

* `baseUrl`: the provider's API base URL; `/chat/completions` is appended. `${ENV_VAR}` placeholders are replaced from the environment.
* `apiKey`: the API key, sent as a Bearer token. Use a `${ENV_VAR}` placeholder to read it from the environment rather than storing it in the file
* `models`: list of models, each with:
  * `name`: short name used to select the model (must not contain `/`).
  * `id`: the model name expected by the API.
  * `tools` (optional, default `true`): whether the model supports tool calling.
  * `stopChar` (optional, default `false`): for models that tend to truncate long answers without reporting it (e.g. llama).
  * `maxTokens` (optional, default 2048): the `max_tokens` limit per response. Increase for reasoning models that use many tokens thinking.
  * `extraParams` (optional): an object of model-specific parameters to be merged into the request body, e.g. `{"reasoning_effort": "high"}`.
  * `streamUsage` (optional, default `true`): send `stream_options.include_usage` so the provider reports token usage. Set to `false` for models that reject it.

Top-level settings (both optional):
* `defaultModel`: model to use on startup. Defaults to the first model.
* `compactionModel`: model to use for compacting the conversation history. Defaults to the current model.

You can specify which model to use on startup, rather than using the default model:
```bash
hans --model=cloudflare/gpt-oss-120b
```

You can change model during use with the `/model` command.

Specify a model using `<provider>/<name>`, or just `<name>` if no other provider has a model with that name.

## MCP tools

You can configure MCP servers to allow the model to use custom tools, such as file system access, web fetch and code editing. Tool usage is supported by most modern LLMs.

To configure your choice of MCP servers and tools, create a `mcp.json` file in the same directory as the main script and add your MCP configuration. The JSON format closely matches Claude Desktop's MCP Server config. See the [example MCP config](./mcp.json.example) to get started.

### Tool permissions

You will be asked for permission when a tool call is made. You can choose to allow or deny all subsequent calls to the same tool. These choices are saved under the `permissions` key in `settings.json`, and apply to future sessions.

Your tool allow permissions don't apply when a tool tries to access a path outside the current working directory - see [File system access](#file-system-access).


## Built-in tools

Hans has a built-in tool to run shell commands. `hans__run_shell` runs a non-interactive bash command in the working directory and returns its exit code, stdout and stderr. It is always available alongside your MCP tools, and in code mode it is called by model-generated code with `call_tool('hans', 'run_shell', {'command': 'npm test'})`.

Commands have no stdin and long output is shortened, keeping the start and end. Commands time out after 120 seconds by default (the model can ask for longer), and can be interrupted by the user pressing Ctrl-C.

### Shell permissions

You are asked before each new command runs. Choosing 'allow always' or 'deny always' is saved in `settings.json`, with the other tool permissions, as a `shell(<command>)` entry, e.g.

```json
{
  "permissions": {
    "allow": ["shell(npm test)", "shell(git status)", "shell(ls)"],
    "deny": ["shell(rm)"]
  }
}
```

A permission covers variations of the same command: it is for the executable plus the subcommand (or script) that decides what it does. So `shell(npm test)` allows `npm test -- --watch`, but `npm install` is asked about separately, as is `git push` when only `git status` is allowed. `python -m pytest` and `node build.js` are keyed on the module or script, and `npm run lint` and `npx jest` on the script or package. Other commands are keyed on the executable alone, so `shell(ls)` allows `ls -la src`.

Chained commands (`|`, `&&`, `||`, `;`, `&` and new lines) are split, and each part needs its own permission. If any part is denied, the whole command is refused.

You are always asked, with no 'always' option, if the command is potentially risky:
* uses `$(...)`, backticks, variable expansion, redirection to a file, here-documents, subshells or background processes,
* starts other commands or shell code, such as `sudo`, `env`, `xargs`, `bash -c`, `eval`, `find -exec` or `python -c`, or sets environment variables before the command,
* refers to a path outside the working directory.

This is a best-effort check, so only allow commands that you are happy for the model to run.

## File system access

The working directory is used to restrict tool access to your file system. It is initially the directory you launched from, and can be changed with the `/cd` command. 

If a tool call has a path argument outside the working directory, you will always be prompted, regardless of your tool permission settings. 

In your MCP config, use the `${cwd}` placeholder in a MCP server's `args`, `cwd`, `env` or `url` parameters - it will be replaced with the working directory whenever a tool is called.

## Code mode

When using MCP servers, exposing every tool definition to the model can use a lot of [context](https://www.anthropic.com/engineering/code-execution-with-mcp). When the model makes sequential tool calls, the multiple round-trips to the model with intermediate tool results can cause high token usage. [Code Mode](https://blog.cloudflare.com/code-mode/) addresses this by asking the model to write code to call tools, rather than calling tools directly.

Hans supports Code Mode, using a Python sandbox to run model-generated code. To launch it in Code Mode:

```bash
hans --codemode
```

When in Code Mode, Hans will expose just two tools to the model:

* `search`: runs Python that filters the catalog of tools (by name, server, description, input schema), so the model finds only the tools it needs. `search` cannot call MCP tools.
* `execute_code`: runs Python that can call MCP tools with `call_tool(server, tool, args)`. This allows the model to chain several tool calls and process the results in one script, resulting in more efficient token usage.

```bash
hans --codemode
```

Code runs in the [Monty](https://github.com/pydantic/monty) sandbox, which has no file system, environment variable or network access. The only way out is through the `call_tool` API, which enables the model's code to call the MCP tools you have configured, and the built-in shell tool. Each `call_tool` goes through the normal permission checks described above, so the user can approve or deny them. Monty supports a subset of Python (no third-party libraries and a limited standard library). Runs are limited to 10 seconds of execution and 256MB of memory, and output is truncated if too long.

## Development

`src/hans/cli.py` is the entry point; the rest of the code is in `src/hans/core/`.

Run the tests with:

```bash
pip install -e ".[dev]"
pytest
```
