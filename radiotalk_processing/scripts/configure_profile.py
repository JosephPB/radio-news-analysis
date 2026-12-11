"""Render an existing OpenSearch client profile from deployment environment values.

Offline only: no endpoint contact, index creation, data processing, or secrets saved.
Application clients continue to consume their existing JSON/config environment API.
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from radiotalk.common import ROOT
from radiotalk.events import read_json


def configured_profile(template, environ):
    profile = deepcopy(template)
    connection = profile['connection']
    if any(key in connection for key in ('username', 'password', 'api_key', 'authorization')):
        raise ValueError('Use credential environment references, never inline secret fields')
    allowed = {'hosts','hosts_env','verify_certs','ca_cert_path_env','auth','username_env','password_env','allow_plain_http_loopback_only'}
    if set(connection)-allowed:
        raise ValueError('Unsupported connection keys; use the existing environment-reference profile format')
    for host in connection['hosts']:
        parsed = urlsplit(host)
        if parsed.username or parsed.password:
            raise ValueError('Never put inline credentials in a template URL')
    for variable, key in [('RADIOTALK_SNIPPETS_ALIAS','snippets_alias'),
                          ('RADIOTALK_CONTEXT_ALIAS','context_alias')]:
        value = environ.get(variable, profile['indexes'][key])
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,127}', value):
            raise ValueError(f'{variable}: use a lowercase ASCII alias (letters, digits, dash, underscore)')
        profile['indexes'][key] = value
    if profile['indexes']['snippets_alias'] == profile['indexes']['context_alias']:
        raise ValueError('Snippet and context aliases must differ')
    for variable, key, minimum in [('RADIOTALK_SHARDS','number_of_shards',1),
                                   ('RADIOTALK_REPLICAS','number_of_replicas',0)]:
        raw = environ.get(variable, str(profile['index_settings'][key]))
        if not re.fullmatch(r'\d+', raw) or int(raw) < minimum:
            raise ValueError(f'{variable}: expected an integer >= {minimum}')
        profile['index_settings'][key] = int(raw)
    # URL/CA/credential *references* remain in the profile. The existing client
    # resolves those environment variables at runtime; do not persist their values.
    return profile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', type=Path, default=Path(os.environ.get('RADIOTALK_PROFILE_TEMPLATE', ROOT/'config/opensearch/local.json')))
    parser.add_argument('--output', type=Path, default=Path(os.environ.get('RADIOTALK_CONFIG', '.local/opensearch.json')))
    args = parser.parse_args(argv)
    try:
        profile = configured_profile(read_json(args.template), os.environ)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(profile, indent=2, ensure_ascii=False)+'\n')
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f'Profile configuration failed: {exc}\n')
    print(f'Created {args.output}; use --config with CLI commands and RADIOTALK_UI_CONFIG for the UI.')


if __name__ == '__main__':
    main()
