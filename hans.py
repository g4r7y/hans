#!/usr/bin/env python3
import os
import sys
import argparse
from core import state, providers, llm, mcp_client, permissions
from core.agent import Chat
from core.render import render_markdown
from core.ui import BR_GREEN, GREEN, YELLOW, RED, COL_END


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
