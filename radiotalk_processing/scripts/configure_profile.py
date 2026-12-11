"""Render an existing OpenSearch client profile from deployment environment values.

Offline only: no endpoint contact, index creation, data processing, or secrets saved.
Application clients continue to consume their existing JSON/config environment API."""
import argparse
import json
import os
from pathlib import Path
from radiotalk.common import ROOT
from radiotalk.events import read_json
from radiotalk.profiles import (
    configured_profile
)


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
