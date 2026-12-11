"""Download and index one RadioTalk month at a time and publish a pinned search profile."""
import argparse
from calendar import month_name
from copy import deepcopy
import fcntl
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import ROOT, file_hash, load_json, write_json
from radiotalk.ingest import ingest
from radiotalk.search import successful
from radiotalk_processing.scripts.download import download
from radiotalk_processing.scripts.run_month_experiment import RECORDS, SOURCE_SHA

MONTHS = ('2018_10', '2018_11', '2018_12', '2019_1', '2019_2', '2019_3')
GIB = 2**30
SCOPES = ('snippets', 'context')


def inventory():
    listing = ET.parse(ROOT / 'docs/source_listing.xml')
    return {entry.findtext('{*}Key'): (int(entry.findtext('{*}Size')), entry.findtext('{*}ETag'))
            for entry in listing.findall('{*}Contents')}


def month_config(base, month):
    config = deepcopy(base)
    for scope in SCOPES:
        config['indexes'][f'{scope}_alias'] = f'radiotalk_{month}_{scope}'
    return config


def read_month_report(folder):
    paths = sorted(folder.glob('*/build.json'))
    if len(paths) != 1:
        raise ValueError(f'Expected one build manifest under {folder}, found {len(paths)}')
    path = paths[0]
    return path, load_json(path)


def check_month(config, month, report, checksum):
    source = report['source_inputs']
    if (report['status'] != 'complete' or report['quarantined'] != 0 or len(source) != 1
        or source[0]['layout'] != 'monthly' or source[0]['source_object_sha256'] != checksum
        or not source[0]['source_uri'].endswith(f'/v1.0/monthly/{month}.json.gz')):
        raise ValueError(f'{month}: expected one complete build from the selected release archive')

    api = RadioTalkSearch(Client(config))
    backend = api.backend
    names = list(backend.indexes.values())
    if (backend.build_hash != report['build_hash'] or names != report['physical_indexes']
        or {name: backend.index_uuids[scope] for scope, name in backend.indexes.items()} != report['index_uuids']):
        raise ValueError(f'{month}: aliases do not match the completed build manifest')

    for scope, name in backend.indexes.items():
        key = 'indexed_snippets' if scope == 'snippets' else 'indexed_contexts'
        expected = report[key]
        result = successful(backend.client.request('GET', f'/{name}/_count'))
        if expected <= 0 or result['count'] != expected:
            raise ValueError(f'{month}: index count differs from build manifest for {scope}')
    if month == MONTHS[0] and report['indexed_snippets'] != RECORDS:
        raise ValueError('October source count differs from the known release count')

    context = backend.indexes['context']
    membership = successful(backend.client.request('POST', f'/{context}/_search?allow_partial_search_results=false',
        {'size': 0, 'track_total_hits': False, 'aggs': {'members': {'sum': {'field': 'snippet_count'}}}}))
    if membership['aggregations']['members']['value'] != report['indexed_snippets']:
        raise ValueError(f'{month}: context membership does not reconcile with snippets')
    api._verify_snapshot()
    return {'month': month, 'source_sha256': checksum, 'build_hash': backend.build_hash,
            'indexes': backend.indexes, 'index_uuids': backend.index_uuids,
            'snippets': report['indexed_snippets'], 'context': report['indexed_contexts']}


def run(args):
    base = load_json(args.config)
    if 'monthly_collection' in base:
        raise ValueError('Use the original October profile as --config')
    # Keep the existing request settings for the frontend. Longer administrative
    # requests can occur during indexing and membership verification.
    admin = deepcopy(base)
    admin['request']['timeout_seconds'] = max(300, admin['request']['timeout_seconds'])
    Client(admin).version()
    listing = inventory()
    members = []
    for position, month in enumerate(MONTHS, 1):
        year, number = month.split('_')
        print(f'[{position}/{len(MONTHS)}] {month_name[int(number)]} {year} ({month})', flush=True)
        october = month == MONTHS[0]
        path = args.data_dir / f'{month}.json.gz'
        size, etag = listing[f'v1.0/monthly/{month}.json.gz']
        folder = args.october_builds if october else args.work_dir / month
        config = admin if october else month_config(admin, month)
        manifests = list(folder.glob('*/build.json'))
        if october or manifests:
            manifest, report = read_month_report(folder)
        else:
            manifest, report = None, None
        already_indexed = report is not None and report['status'] == 'complete'
        if october and not already_indexed:
            raise ValueError('Finish the existing October build before adding further months')
        if not already_indexed:
            if report and not args.resume:
                raise ValueError(f'{month}: prior build is {report["status"]}; review it, then use --resume')
            remaining = shutil.disk_usage(args.work_dir).free
            if remaining < args.min_free_gib * GIB:
                raise ValueError(f'{month}: {remaining / GIB:.1f} GiB free; need the configured '
                                 f'{args.min_free_gib} GiB at {args.work_dir}')
            if not path.exists():
                print(f'{month}: downloading {path.name}', flush=True)
                download(month, path, expected=(size, etag))
        if not path.is_file() or path.stat().st_size != size:
            raise ValueError(f'{path}: missing or size differs from the release inventory')
        checksum = file_hash(path)
        if october and checksum != SOURCE_SHA:
            raise ValueError('October archive checksum differs from the pinned release')
        if not already_indexed:
            if report and (len(report['source_inputs']) != 1
                           or report['source_inputs'][0]['input_sha256'] != checksum):
                raise ValueError(f'{month}: archive differs from the interrupted build')
            print(f'{month}: indexing {path}', flush=True)
            client = Client(config)
            report = ingest(client, [path], f'rt-{month}-v1', work_dir=folder, resume=args.resume,
                            expected_build_hash=report['build_hash'] if report else None)
            manifest = folder / report['build_id'] / 'build.json'
        print(f'{month}: verifying {"the existing build" if already_indexed else "the indexed build"}',
              flush=True)
        members.append(check_month(config, month, report, checksum))
        if not october and args.reclaim_staging:
            (manifest.parent / 'sort.sqlite').unlink(missing_ok=True)
        print(f'{month}: verified {report["indexed_snippets"]:,} snippets and '
              f'{report["indexed_contexts"]:,} contexts', flush=True)

    profile = deepcopy(base)
    profile['monthly_collection'] = {'corpus_id': 'radiotalk-2018-10-to-2019-03-v1', 'months': members}
    validation_profile = deepcopy(profile)
    validation_profile['request'] = admin['request']
    api = RadioTalkSearch(Client(validation_profile))
    api._verify_snapshot()
    for scope in SCOPES:
        total = successful(api.backend.client.request('GET', f'/{api.backend.indexes[scope]}/_count'))['count']
        if total != sum(member[scope] for member in members):
            raise ValueError(f'Collection count does not reconcile for {scope}')
    write_json(args.output, profile)
    print(f'Published the six-month search profile at {args.output}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('.local/ec2/opensearch.json'))
    parser.add_argument('--data-dir', type=Path, default=Path('data'))
    parser.add_argument('--october-builds', type=Path, default=Path('data/aws-october/builds'))
    parser.add_argument('--work-dir', type=Path, default=Path('data/monthly-corpus'))
    parser.add_argument('--output', type=Path, default=Path('.local/ec2/october-march.json'))
    parser.add_argument('--min-free-gib', type=int, default=100)
    parser.add_argument('--reclaim-staging', action='store_true', help='Remove generated SQLite staging after each verified new month')
    parser.add_argument('--resume', action='store_true', help='Retry an exact interrupted unpublished month')
    args = parser.parse_args()
    if args.min_free_gib < 1:
        parser.error('--min-free-gib must be positive')
    if args.output.resolve() == args.config.resolve():
        parser.error('The output profile must be separate from the original October profile')
    args.work_dir.mkdir(parents=True, exist_ok=True)
    with (args.work_dir / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, 'Another monthly corpus runner is using this work directory\n')
        try:
            run(args)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f'Monthly corpus stopped: {exc}\n')


if __name__ == '__main__':
    main()
