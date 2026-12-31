import json

import pytest

from hans.core import providers

PROVIDERS = {
  'one': { 'baseUrl': 'http://a', 'models': [{ 'name': 'Alpha', 'id': 'a' }, { 'name': 'shared', 'id': 's1' }] },
  'two': { 'baseUrl': 'http://b', 'models': [{ 'name': 'shared', 'id': 's2' }] },
}


def test_find_model_by_full_ref_is_case_insensitive():
  (provider, model), err = providers.find_model('One/alpha', PROVIDERS)
  assert err is None
  assert (provider, model['id']) == ('one', 'a')


def test_find_model_by_unique_bare_name():
  (provider, _), err = providers.find_model('alpha', PROVIDERS)
  assert err is None and provider == 'one'


def test_find_model_ambiguous_and_unknown():
  assert 'ambiguous' in providers.find_model('shared', PROVIDERS)[1]
  assert providers.find_model('two/shared', PROVIDERS)[1] is None
  assert 'Unknown' in providers.find_model('nope', PROVIDERS)[1]


def test_valid_config():
  assert providers._validate_providers_config({ 'providers': PROVIDERS }) is None


@pytest.mark.parametrize('config', [
  [],
  {},
  { 'providers': {} },
  { 'providers': { 'a/b': { 'baseUrl': 'x', 'models': [{ 'name': 'm', 'id': 'i' }] } } },
  { 'providers': { 'a': { 'baseUrl': 'x', 'models': [] } } },
  { 'providers': { 'a': { 'baseUrl': 'x', 'models': [{ 'name': 'm', 'id': 'i' }, { 'name': 'M', 'id': 'j' }] } } },
  { 'providers': { 'a': { 'baseUrl': 'x', 'models': [{ 'name': 'm', 'id': 'i', 'maxTokens': 0 }] } } },
])
def test_invalid_configs_are_rejected(config):
  assert providers._validate_providers_config(config)


def test_load_providers_config_reads_providers_json(tmp_path):
  (tmp_path / 'providers.json').write_text(json.dumps({ 'defaultModel': 'alpha', 'providers': PROVIDERS }))
  assert providers.load_providers_config() is None
  assert providers.providers_config == PROVIDERS
  assert providers.default_model_ref == 'alpha'


def test_load_providers_config_reports_missing_file():
  assert 'not found' in providers.load_providers_config()


def test_load_providers_config_rejects_unknown_default(tmp_path):
  (tmp_path / 'providers.json').write_text(json.dumps({ 'defaultModel': 'nope', 'providers': PROVIDERS }))
  assert 'defaultModel' in providers.load_providers_config()
