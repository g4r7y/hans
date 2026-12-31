import json
import os
from hans.core import config

# default for all models, unless over-ridden in providers.json
DEFAULT_MAX_TOKENS = 2048

# providers config, read from providers.json at startup and on /model command
# provider name -> provider config
providers_config: dict[str, dict] = {}

# default model, as defined in providers config
default_model_ref: str | None = None
# model to use for compaction, as defined in providers config
compaction_model_ref: str | None = None


def _validate_providers_config(loaded) -> str | None:
  """Check the structure of a providers.json config. Returns an error message, or None if valid."""
  if not isinstance(loaded, dict):
    return 'top level must be an object'
  for key in ('defaultModel', 'compactionModel'):
    if key in loaded and not (isinstance(loaded[key], str) and loaded[key]):
      return f"'{key}' must be a non-empty string"
  providers = loaded.get('providers')
  if not isinstance(providers, dict) or not providers:
    return "'providers' must be a non-empty object"
  for pname, provider in providers.items():
    if not pname or '/' in pname:
      return f"invalid provider name '{pname}' (must not be empty or contain '/')"
    if not isinstance(provider, dict):
      return f"provider '{pname}' must be an object"
    if not (isinstance(provider.get('baseUrl'), str) and provider['baseUrl']):
      return f"provider '{pname}': 'baseUrl' must be a non-empty string"
    if 'apiKey' in provider and not (isinstance(provider['apiKey'], str) and provider['apiKey']):
      return f"provider '{pname}': 'apiKey' must be a non-empty string"
    models = provider.get('models')
    if not isinstance(models, list) or not models:
      return f"provider '{pname}': 'models' must be a non-empty list"
    seen = set()
    for model in models:
      if not isinstance(model, dict):
        return f"provider '{pname}': each model must be an object"
      for key in ('name', 'id'):
        if not (isinstance(model.get(key), str) and model[key]):
          return f"provider '{pname}': each model needs a non-empty '{key}'"
      if '/' in model['name']:
        return f"provider '{pname}': model name '{model['name']}' must not contain '/'"
      if model['name'].lower() in seen:
        return f"provider '{pname}': duplicate model name '{model['name']}'"
      seen.add(model['name'].lower())
      for key in ('tools', 'stopChar', 'streamUsage'):
        if key in model and not isinstance(model[key], bool):
          return f"model '{pname}/{model['name']}': '{key}' must be true or false"
      if 'maxTokens' in model and (isinstance(model['maxTokens'], bool) or not isinstance(model['maxTokens'], int) or model['maxTokens'] < 1):
        return f"model '{pname}/{model['name']}': 'maxTokens' must be a positive integer"
      if 'extraParams' in model and not isinstance(model['extraParams'], dict):
        return f"model '{pname}/{model['name']}': 'extraParams' must be an object"
  return None

def find_model(query: str, providers: dict | None = None) -> tuple[tuple[str, dict] | None, str | None]:
  """Look up a model by 'provider/name', or by bare 'name' if it is unique across providers.
  Returns ((provider_name, model), None) or (None, error message).
  """
  providers = providers_config if providers is None else providers
  query = query.strip().lower()
  if '/' in query:
    provider_query, model_query = query.split('/', 1)
  else:
    provider_query, model_query = None, query
    
  # find matches for provider and model
  matches: list[tuple[str, dict]] = []
  for provider_name, provider in providers.items():
    if provider_query is None or provider_name.lower() == provider_query:
        for model in provider['models']:
            if model['name'].lower() == model_query:
                matches.append((provider_name, model))

  if not matches:
    return None, f"Unknown model '{model_query}'."
  if len(matches) > 1:
    options = ', '.join(f'{pname}/{model["name"]}' for pname, model in matches)
    return None, f"Model name '{model_query}' is ambiguous. Use one of: {options}"
  return matches[0], None

def _missing_env_vars(provider: dict) -> list[str]:
  """Returns list of any unset env vars in a provider's config.
  Looks for ${VAR} in the baseUrl or apiKey settings.
  """
  names = config.ENV_PLACEHOLDER.findall(provider['baseUrl']) + config.ENV_PLACEHOLDER.findall(provider.get('apiKey') or '')
  return [name for name in dict.fromkeys(names) if not os.environ.get(name)]

def _interpolate_env(value: str) -> str:
  return config.ENV_PLACEHOLDER.sub(lambda m: os.environ[m.group(1)], value)

def resolve_model(model_query: str) -> tuple[dict | None, str | None]:
  """Looks up a model and resolves it into a dict containing all required model parameters.
  Interpolates any env vars specified in the config.
  Returns (model config, None) if successful or (None, error message) if model could not be fully resolved.
  """
  found, err = find_model(model_query)
  if err:
    return None, err
  pname, model = found
  provider = providers_config[pname]
  missing = _missing_env_vars(provider)
  if missing:
    return None, f"Provider '{pname}' needs env var {', '.join(missing)} to be set."
  base_url = _interpolate_env(provider['baseUrl'])
  return {
    'ref': f'{pname}/{model["name"]}',
    'id': model['id'],
    'url': base_url.rstrip('/') + '/chat/completions',
    'api_key': _interpolate_env(provider['apiKey']) if provider.get('apiKey') else None,
    'tools': model.get('tools', True),
    'stop_char': model.get('stopChar', False),
    'max_tokens': model.get('maxTokens', DEFAULT_MAX_TOKENS),
    'stream_usage': model.get('streamUsage', True),
    'extra_params': dict(model.get('extraParams') or {}),
  }, None

def available_models() -> dict[str, list[str]]:
  """Models grouped by provider, excluding providers whose env vars are not set."""
  return {
    pname: [f'{pname}/{model["name"]}' for model in provider['models']]
    for pname, provider in providers_config.items() if not _missing_env_vars(provider)
  }

def load_providers_config() -> str | None:
  """Read the providers config from json file. Returns an error message on failure, in which case any
  previously loaded config is left unchanged."""
  global providers_config, default_model_ref, compaction_model_ref
  path = config.providers_path()
  try:
    with open(path, 'r') as f:
      config_content = json.load(f)
  except FileNotFoundError:
    return f'Providers config file not found: {path}. Copy config/providers.json.example to {path} and edit it.'
  except json.JSONDecodeError as err:
    return f'Providers config file {path} does not contain valid JSON: {err}'
  err = _validate_providers_config(config_content)
  if err:
    return f'Invalid providers config in {path}: {err}'
  for key in ('defaultModel', 'compactionModel'):
    if key in config_content:
      _, err = find_model(config_content[key], config_content['providers'])
      if err:
        return f"Invalid providers config in {path}: '{key}': {err}"
  providers_config = config_content['providers']
  default_model_ref = config_content.get('defaultModel')
  compaction_model_ref = config_content.get('compactionModel')
  return None

def initial_model_ref() -> str:
  """The model to use at startup when none is given: defaultModel, else the first model listed."""
  if default_model_ref:
    return default_model_ref
  provider_name, provider = next(iter(providers_config.items()))
  return f'{provider_name}/{provider["models"][0]["name"]}'
